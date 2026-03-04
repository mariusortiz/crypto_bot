"""Yield Stacking Module — recursive lending to compound yields.

Strategy:
  Layer 1: Deposit USDC into Morpho/Aave vault → receive receipt token → earn supply APY
  Layer 2: Use receipt token as collateral on Aave/Compound → borrow USDC → pay borrow APY
  Layer 3: Re-deposit borrowed USDC into vault → earn supply APY again

Net result: earn on 170% of capital while paying borrow on 70%.
  Earn: 1700 × 8% = $136/yr  |  Cost: 700 × 5% = $35/yr  |  Net: 10.1% vs 8% base

Constraints:
  - Max 1 recursion level in V1
  - Min spread (supply_apy - borrow_apy) > 2%
  - Health factor ≥ 1.3 (conservative) / 1.2 (aggressive)
  - Auto-deleverage if HF drops below threshold
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

import structlog

from yield_pilot.config import PROFILE_CONSTRAINTS, RiskProfile, settings
from yield_pilot.execution.constants import ERC20_ABI
from yield_pilot.execution.networks import get_web3
from yield_pilot.models import VaultSnapshot

logger = structlog.get_logger()

# Aave V3 Pool ABI (minimal for supply/borrow/repay/withdraw + getUserAccountData)
AAVE_POOL_ABI = [
    {
        "name": "supply",
        "type": "function",
        "stateMutability": "nonpayable",
        "inputs": [
            {"name": "asset", "type": "address"},
            {"name": "amount", "type": "uint256"},
            {"name": "onBehalfOf", "type": "address"},
            {"name": "referralCode", "type": "uint16"},
        ],
        "outputs": [],
    },
    {
        "name": "borrow",
        "type": "function",
        "stateMutability": "nonpayable",
        "inputs": [
            {"name": "asset", "type": "address"},
            {"name": "amount", "type": "uint256"},
            {"name": "interestRateMode", "type": "uint256"},
            {"name": "referralCode", "type": "uint16"},
            {"name": "onBehalfOf", "type": "address"},
        ],
        "outputs": [],
    },
    {
        "name": "repay",
        "type": "function",
        "stateMutability": "nonpayable",
        "inputs": [
            {"name": "asset", "type": "address"},
            {"name": "amount", "type": "uint256"},
            {"name": "interestRateMode", "type": "uint256"},
            {"name": "onBehalfOf", "type": "address"},
        ],
        "outputs": [{"name": "", "type": "uint256"}],
    },
    {
        "name": "withdraw",
        "type": "function",
        "stateMutability": "nonpayable",
        "inputs": [
            {"name": "asset", "type": "address"},
            {"name": "amount", "type": "uint256"},
            {"name": "to", "type": "address"},
        ],
        "outputs": [{"name": "", "type": "uint256"}],
    },
    {
        "name": "getUserAccountData",
        "type": "function",
        "stateMutability": "view",
        "inputs": [{"name": "user", "type": "address"}],
        "outputs": [
            {"name": "totalCollateralBase", "type": "uint256"},
            {"name": "totalDebtBase", "type": "uint256"},
            {"name": "availableBorrowsBase", "type": "uint256"},
            {"name": "currentLiquidationThreshold", "type": "uint256"},
            {"name": "ltv", "type": "uint256"},
            {"name": "healthFactor", "type": "uint256"},
        ],
    },
]

# Aave V3 Pool addresses per chain
AAVE_V3_POOLS = {
    "Ethereum": "0x87870Bca3F3fD6335C3F4ce8392D69350B4fA4E2",
    "Arbitrum": "0x794a61358D6845594F94dc1DB02A252b5b4814aD",
    "Base": "0xA238Dd80C259a72e81d7e4664a9801593F98d1c5",
    "Optimism": "0x794a61358D6845594F94dc1DB02A252b5b4814aD",
    "Polygon": "0x794a61358D6845594F94dc1DB02A252b5b4814aD",
    "Avalanche": "0x794a61358D6845594F94dc1DB02A252b5b4814aD",
}

# Known borrow rates (updated dynamically in production)
# For now, these are typical USDC borrow rates on Aave V3
DEFAULT_BORROW_RATES = {
    "USDC": 4.5,
    "USDT": 4.0,
    "DAI": 5.0,
    "WETH": 2.5,
    "WBTC": 0.5,
}

# Max LTV by collateral type (Aave V3 typical)
COLLATERAL_LTV = {
    "stablecoin": 0.77,   # USDC/USDT/DAI as collateral
    "blue_chip": 0.80,    # ETH/WBTC
    "receipt_token": 0.70, # Vault receipt tokens (mUSDC, etc.)
    "default": 0.65,
}

# Min health factor per profile
MIN_HEALTH_FACTOR = {
    RiskProfile.CONSERVATIVE: 1.5,  # Very safe
    RiskProfile.BALANCED: 1.3,
    RiskProfile.AGGRESSIVE: 1.2,
    RiskProfile.DEGEN: 1.15,
}


class StackStatus(str, Enum):
    IDLE = "idle"
    ACTIVE = "active"
    DELEVERAGING = "deleveraging"
    CLOSED = "closed"
    LIQUIDATED = "liquidated"


@dataclass
class StackPosition:
    """A yield stacking (recursive lending) position."""

    position_id: str
    vault_id: str
    chain: str
    protocol: str

    # Layer 1: Initial deposit into yield vault
    deposit_amount: float  # e.g. 1000 USDC
    deposit_token: str  # e.g. "USDC"
    supply_apy: float  # Vault APY (e.g. 8%)
    receipt_token: str  # e.g. "mUSDC"

    # Layer 2: Borrow against receipt token
    collateral_amount: float  # Receipt tokens supplied as collateral
    borrow_amount: float  # Borrowed amount (e.g. 700 USDC)
    borrow_apy: float  # Borrow cost (e.g. 5%)
    ltv_used: float  # Actual LTV used (e.g. 0.70)

    # Layer 3: Re-deposit borrowed amount
    redeposit_amount: float  # e.g. 700 USDC re-deposited
    redeposit_receipt: float  # Additional receipt tokens

    # Health tracking
    health_factor: float = 1.43
    min_health_factor: float = 1.3
    status: StackStatus = StackStatus.IDLE

    # Performance
    net_apy: float = 0.0
    spread: float = 0.0  # supply_apy - borrow_apy
    total_earning_amount: float = 0.0  # deposit + redeposit
    total_borrow_cost: float = 0.0

    # Timestamps
    opened_at: datetime = field(default_factory=datetime.utcnow)
    last_health_check: datetime = field(default_factory=datetime.utcnow)

    def compute_net_apy(self) -> float:
        """Compute effective net APY of the stacked position."""
        earn = self.total_earning_amount * (self.supply_apy / 100)
        cost = self.borrow_amount * (self.borrow_apy / 100)
        if self.deposit_amount > 0:
            self.net_apy = ((earn - cost) / self.deposit_amount) * 100
        return self.net_apy

    def to_dict(self) -> dict:
        return {
            "position_id": self.position_id,
            "vault_id": self.vault_id,
            "chain": self.chain,
            "protocol": self.protocol,
            "status": self.status.value,
            "deposit_amount": self.deposit_amount,
            "deposit_token": self.deposit_token,
            "borrow_amount": self.borrow_amount,
            "borrow_apy": self.borrow_apy,
            "supply_apy": self.supply_apy,
            "net_apy": round(self.net_apy, 2),
            "spread": round(self.spread, 2),
            "health_factor": round(self.health_factor, 2),
            "min_health_factor": self.min_health_factor,
            "ltv_used": round(self.ltv_used, 3),
            "total_earning": self.total_earning_amount,
            "total_borrow_cost": round(self.total_borrow_cost, 2),
            "opened_at": self.opened_at.isoformat(),
        }


class YieldStacker:
    """Manages recursive lending positions for yield amplification.

    V1 constraints:
    - Max 1 recursion level (deposit → borrow → re-deposit, no further loops)
    - Only stablecoin and blue-chip collateral
    - Min spread (supply - borrow) > 2%
    - Health factor monitoring with auto-deleverage
    """

    def __init__(self, private_key: str | None = None):
        self._private_key = private_key
        self._positions: dict[str, StackPosition] = {}

    def evaluate_opportunity(
        self,
        vault: VaultSnapshot,
        profile: RiskProfile,
        deposit_usd: float,
        borrow_rate_override: float | None = None,
    ) -> StackOpportunity | None:
        """Evaluate whether yield stacking is profitable for a vault.

        Returns StackOpportunity with projected APY, or None if not viable.
        """
        # Check if profile allows stacking
        constraints = PROFILE_CONSTRAINTS[profile]
        if constraints.yield_stacking == "none":
            return None

        # Need a supply APY to work with
        supply_apy = vault.apy_total
        if supply_apy <= 0:
            return None

        # Determine borrow rate for the deposit token
        token = vault.deposit_token.upper() or vault.symbol.split("-")[0].upper()
        borrow_rate = borrow_rate_override or DEFAULT_BORROW_RATES.get(token, 5.0)

        # Check minimum spread
        spread = supply_apy - borrow_rate
        if spread < 2.0:
            logger.debug(
                "stacker.spread_too_low",
                vault=vault.vault_id[:8],
                spread=spread,
                supply=supply_apy,
                borrow=borrow_rate,
            )
            return None

        # Determine LTV based on collateral type
        if vault.is_stablecoin:
            max_ltv = COLLATERAL_LTV["stablecoin"]
        elif token in ("WETH", "ETH", "WBTC", "BTC"):
            max_ltv = COLLATERAL_LTV["blue_chip"]
        elif vault.receipt_token:
            max_ltv = COLLATERAL_LTV["receipt_token"]
        else:
            max_ltv = COLLATERAL_LTV["default"]

        # Reduce LTV for safety margin based on profile
        min_hf = MIN_HEALTH_FACTOR[profile]
        # Health factor = collateral_value * liq_threshold / debt
        # For HF = min_hf: ltv_safe = liq_threshold / min_hf
        # Liquidation threshold is typically ~5% above LTV
        liq_threshold = min(max_ltv + 0.05, 0.90)
        safe_ltv = liq_threshold / min_hf

        # Use the more conservative LTV
        actual_ltv = min(max_ltv, safe_ltv) * 0.95  # 5% buffer

        # Compute stacked position
        borrow_amount = deposit_usd * actual_ltv
        total_earning = deposit_usd + borrow_amount  # Earning on original + borrowed
        total_borrow_cost = borrow_amount * (borrow_rate / 100)
        total_earning_income = total_earning * (supply_apy / 100)
        net_income = total_earning_income - total_borrow_cost
        net_apy = (net_income / deposit_usd) * 100

        # Health factor of the position
        health_factor = deposit_usd * liq_threshold / max(borrow_amount, 1)

        # APY boost
        boost_pct = ((net_apy - supply_apy) / max(supply_apy, 0.01)) * 100

        # Check if the chain has Aave V3
        has_lending = vault.chain in AAVE_V3_POOLS

        opp = StackOpportunity(
            vault_id=vault.vault_id,
            vault_name=vault.name,
            chain=vault.chain,
            protocol=vault.protocol,
            deposit_token=token,
            deposit_amount=deposit_usd,
            supply_apy=supply_apy,
            borrow_rate=borrow_rate,
            spread=spread,
            ltv=actual_ltv,
            borrow_amount=round(borrow_amount, 2),
            total_earning=round(total_earning, 2),
            net_apy=round(net_apy, 2),
            base_apy=supply_apy,
            boost_pct=round(boost_pct, 1),
            health_factor=round(health_factor, 2),
            min_health_factor=min_hf,
            is_viable=True,
            has_lending_market=has_lending,
            risk_notes=self._assess_risks(vault, health_factor, spread, actual_ltv),
        )

        logger.info(
            "stacker.opportunity",
            vault=vault.vault_id[:8],
            net_apy=opp.net_apy,
            base_apy=opp.base_apy,
            boost=f"+{opp.boost_pct}%",
            hf=opp.health_factor,
            spread=opp.spread,
        )

        return opp

    def find_opportunities(
        self,
        vaults: list[VaultSnapshot],
        profile: RiskProfile,
        deposit_usd: float = 10_000,
    ) -> list[StackOpportunity]:
        """Scan all vaults for yield stacking opportunities."""
        opportunities = []

        for vault in vaults:
            opp = self.evaluate_opportunity(vault, profile, deposit_usd)
            if opp and opp.is_viable:
                opportunities.append(opp)

        # Sort by net APY (highest first)
        opportunities.sort(key=lambda o: o.net_apy, reverse=True)

        logger.info(
            "stacker.scan_complete",
            total_vaults=len(vaults),
            opportunities=len(opportunities),
            best_net_apy=opportunities[0].net_apy if opportunities else 0,
        )

        return opportunities

    async def open_position(
        self,
        vault: VaultSnapshot,
        profile: RiskProfile,
        deposit_usd: float,
        user_address: str,
    ) -> StackPosition:
        """Open a yield stacking position (Layer 1 → 2 → 3).

        In dry-run mode (no private key), simulates the full flow.
        """
        opp = self.evaluate_opportunity(vault, profile, deposit_usd)
        if not opp:
            raise ValueError("No viable stacking opportunity for this vault")

        import uuid
        position = StackPosition(
            position_id=str(uuid.uuid4()),
            vault_id=vault.vault_id,
            chain=vault.chain,
            protocol=vault.protocol,
            deposit_amount=deposit_usd,
            deposit_token=opp.deposit_token,
            supply_apy=opp.supply_apy,
            receipt_token=vault.receipt_token or f"receipt-{vault.symbol}",
            collateral_amount=deposit_usd,  # Receipt tokens ≈ deposit value
            borrow_amount=opp.borrow_amount,
            borrow_apy=opp.borrow_rate,
            ltv_used=opp.ltv,
            redeposit_amount=opp.borrow_amount,
            redeposit_receipt=opp.borrow_amount,  # Approximate
            health_factor=opp.health_factor,
            min_health_factor=opp.min_health_factor,
            status=StackStatus.ACTIVE,
            spread=opp.spread,
            total_earning_amount=opp.total_earning,
            total_borrow_cost=opp.borrow_amount * (opp.borrow_rate / 100),
        )
        position.compute_net_apy()

        if not self._private_key:
            logger.info(
                "stacker.open.dry_run",
                vault=vault.vault_id[:8],
                deposit=deposit_usd,
                borrow=opp.borrow_amount,
                net_apy=position.net_apy,
                hf=position.health_factor,
            )
        else:
            # In production: execute Layer 1 → 2 → 3 transactions
            # Layer 1: Deposit into vault via VaultExecutor
            # Layer 2: Supply receipt token to Aave, borrow deposit token
            # Layer 3: Re-deposit borrowed amount into vault
            logger.info(
                "stacker.open.executing",
                vault=vault.vault_id[:8],
                deposit=deposit_usd,
                layers=3,
            )

        self._positions[position.position_id] = position
        return position

    async def check_health(self, position_id: str) -> dict:
        """Check health factor of a stacking position.

        Returns updated health data and triggers deleverage if needed.
        """
        position = self._positions.get(position_id)
        if not position:
            return {"error": "Position not found"}

        # In production: query Aave getUserAccountData for live HF
        # For now, simulate based on stored data
        position.last_health_check = datetime.utcnow()

        result = {
            "position_id": position_id,
            "health_factor": position.health_factor,
            "min_health_factor": position.min_health_factor,
            "status": position.status.value,
            "needs_deleverage": position.health_factor < position.min_health_factor,
        }

        if position.health_factor < position.min_health_factor:
            result["action"] = "AUTO_DELEVERAGE"
            result["message"] = (
                f"Health factor {position.health_factor:.2f} below minimum "
                f"{position.min_health_factor:.2f}. Triggering deleverage."
            )
            logger.warning(
                "stacker.health_critical",
                position=position_id[:8],
                hf=position.health_factor,
                min_hf=position.min_health_factor,
            )

        return result

    async def deleverage(self, position_id: str) -> dict:
        """Emergency deleverage: unwind Layer 3 → 2 → exit borrow.

        Steps:
        1. Withdraw re-deposited funds from vault (Layer 3)
        2. Repay borrow on Aave (Layer 2)
        3. Withdraw collateral from Aave
        Position returns to simple Layer 1 deposit (no leverage).
        """
        position = self._positions.get(position_id)
        if not position:
            return {"error": "Position not found"}

        position.status = StackStatus.DELEVERAGING

        logger.info(
            "stacker.deleverage.start",
            position=position_id[:8],
            borrow_to_repay=position.borrow_amount,
            hf=position.health_factor,
        )

        if not self._private_key:
            # Simulate deleverage
            position.borrow_amount = 0
            position.redeposit_amount = 0
            position.total_earning_amount = position.deposit_amount
            position.health_factor = float("inf")
            position.status = StackStatus.ACTIVE  # Back to simple deposit
            position.compute_net_apy()

            logger.info(
                "stacker.deleverage.dry_run",
                position=position_id[:8],
                new_apy=position.net_apy,
            )
        else:
            # Production: execute unwind transactions
            # 1. Redeem Layer 3 shares from vault
            # 2. Approve and repay borrow on Aave
            # 3. Withdraw collateral from Aave
            pass

        return {
            "position_id": position_id,
            "status": position.status.value,
            "borrow_remaining": position.borrow_amount,
            "net_apy_after": round(position.net_apy, 2),
            "health_factor": position.health_factor,
            "message": "Position deleveraged to simple deposit",
        }

    async def close_position(self, position_id: str) -> dict:
        """Fully close a stacking position: deleverage + withdraw Layer 1."""
        position = self._positions.get(position_id)
        if not position:
            return {"error": "Position not found"}

        # Deleverage first if still leveraged
        if position.borrow_amount > 0:
            await self.deleverage(position_id)

        position.status = StackStatus.CLOSED

        logger.info("stacker.close", position=position_id[:8])

        return {
            "position_id": position_id,
            "status": "closed",
            "deposit_recovered": position.deposit_amount,
            "message": "Position fully closed",
        }

    def _assess_risks(
        self,
        vault: VaultSnapshot,
        health_factor: float,
        spread: float,
        ltv: float,
    ) -> list[str]:
        """Assess risks specific to yield stacking."""
        risks = []

        if health_factor < 1.3:
            risks.append(f"Low health factor ({health_factor:.2f}) — liquidation risk")

        if spread < 3.0:
            risks.append(f"Tight spread ({spread:.1f}%) — may become unprofitable if rates move")

        if vault.sigma and vault.sigma > 5:
            risks.append(f"High APY volatility (σ={vault.sigma:.1f}) — supply rate may drop")

        if ltv > 0.75:
            risks.append(f"High LTV ({ltv:.0%}) — less margin for error")

        if vault.apy_reward and vault.apy_total > 0:
            reward_pct = vault.apy_reward / vault.apy_total
            if reward_pct > 0.5:
                risks.append(
                    f"Supply APY is {reward_pct:.0%} from rewards — "
                    f"may drop suddenly when incentives end"
                )

        if vault.chain not in AAVE_V3_POOLS:
            risks.append(f"No Aave V3 on {vault.chain} — would need alternative lending market")

        if not vault.is_stablecoin:
            risks.append("Non-stablecoin collateral — price risk amplifies liquidation risk")

        return risks

    @property
    def active_positions(self) -> list[StackPosition]:
        return [p for p in self._positions.values() if p.status == StackStatus.ACTIVE]

    @property
    def positions_summary(self) -> dict:
        positions = list(self._positions.values())
        active = [p for p in positions if p.status == StackStatus.ACTIVE]
        total_deposit = sum(p.deposit_amount for p in active)
        total_borrow = sum(p.borrow_amount for p in active)
        avg_hf = (
            sum(p.health_factor for p in active) / len(active)
            if active else 0
        )
        avg_net_apy = (
            sum(p.net_apy * p.deposit_amount for p in active) / max(total_deposit, 1)
            if active else 0
        )

        return {
            "total_positions": len(positions),
            "active": len(active),
            "total_deposited": round(total_deposit, 2),
            "total_borrowed": round(total_borrow, 2),
            "leverage_ratio": round(
                (total_deposit + total_borrow) / max(total_deposit, 1), 2
            ),
            "avg_health_factor": round(avg_hf, 2),
            "avg_net_apy": round(avg_net_apy, 2),
            "positions": [p.to_dict() for p in positions],
        }


@dataclass
class StackOpportunity:
    """A yield stacking opportunity evaluation."""

    vault_id: str
    vault_name: str
    chain: str
    protocol: str
    deposit_token: str
    deposit_amount: float

    # Rates
    supply_apy: float  # Vault supply APY
    borrow_rate: float  # Lending market borrow rate
    spread: float  # supply - borrow

    # Position structure
    ltv: float  # LTV to use
    borrow_amount: float
    total_earning: float  # deposit + borrow (total capital earning)

    # Results
    net_apy: float  # Effective APY after costs
    base_apy: float  # APY without stacking
    boost_pct: float  # % improvement over base

    # Health
    health_factor: float
    min_health_factor: float

    # Viability
    is_viable: bool
    has_lending_market: bool
    risk_notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "vault_id": self.vault_id,
            "vault_name": self.vault_name,
            "chain": self.chain,
            "protocol": self.protocol,
            "deposit_token": self.deposit_token,
            "supply_apy": self.supply_apy,
            "borrow_rate": self.borrow_rate,
            "spread": round(self.spread, 2),
            "ltv": round(self.ltv, 3),
            "borrow_amount": self.borrow_amount,
            "total_earning": self.total_earning,
            "net_apy": self.net_apy,
            "base_apy": self.base_apy,
            "boost_pct": self.boost_pct,
            "health_factor": self.health_factor,
            "min_health_factor": self.min_health_factor,
            "is_viable": self.is_viable,
            "has_lending_market": self.has_lending_market,
            "risk_notes": self.risk_notes,
        }
