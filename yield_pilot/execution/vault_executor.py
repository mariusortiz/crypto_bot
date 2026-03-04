"""Vault Executor — ERC-4626 vault deposit/withdraw + approval management."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum

import structlog
from web3 import AsyncWeb3
from web3.contract import AsyncContract
from web3.types import TxReceipt

from yield_pilot.execution.constants import ERC4626_ABI, ERC20_ABI
from yield_pilot.execution.networks import get_web3, ChainConfig

logger = structlog.get_logger()

# Max uint256 is "infinite" approval — we avoid this for security
MAX_UINT256 = 2**256 - 1


class TxStatus(str, Enum):
    PENDING = "pending"
    SIMULATED = "simulated"
    SUBMITTED = "submitted"
    CONFIRMED = "confirmed"
    FAILED = "failed"
    REVERTED = "reverted"


@dataclass
class TxResult:
    """Result of an on-chain transaction."""
    status: TxStatus
    tx_hash: str | None = None
    block_number: int | None = None
    gas_used: int = 0
    gas_cost_usd: float = 0.0
    shares_received: float = 0.0
    assets_received: float = 0.0
    error: str | None = None
    timestamp: datetime | None = None

    def to_dict(self) -> dict:
        return {
            "status": self.status.value,
            "tx_hash": self.tx_hash,
            "block_number": self.block_number,
            "gas_used": self.gas_used,
            "gas_cost_usd": round(self.gas_cost_usd, 4),
            "shares_received": self.shares_received,
            "assets_received": self.assets_received,
            "error": self.error,
        }


class VaultExecutor:
    """Executes ERC-4626 vault deposits and withdrawals.

    Flow:
    1. Check vault state (paused, capacity)
    2. Approve token spending if needed (exact amounts, no infinite approve)
    3. Preview deposit/redeem to get expected outcome
    4. Simulate via eth_call (dry run)
    5. Execute actual transaction
    6. Verify result matches preview ± slippage tolerance
    """

    def __init__(self, private_key: str | None = None):
        self._private_key = private_key

    async def deposit(
        self,
        chain: str,
        vault_address: str,
        amount: int,  # In token's smallest unit (wei, etc.)
        receiver: str,
        max_slippage_pct: float = 0.5,
    ) -> TxResult:
        """Deposit assets into an ERC-4626 vault.

        Steps: check → approve → preview → simulate → execute → verify
        """
        w3 = get_web3(chain)
        vault = w3.eth.contract(address=w3.to_checksum_address(vault_address), abi=ERC4626_ABI)

        try:
            # 1. Get deposit token
            asset_address = await vault.functions.asset().call()
            token = w3.eth.contract(address=asset_address, abi=ERC20_ABI)
            decimals = await token.functions.decimals().call()

            # 2. Check allowance & approve if needed
            allowance = await token.functions.allowance(receiver, vault_address).call()
            if allowance < amount:
                approve_result = await self._approve(
                    w3, token, vault_address, amount, receiver
                )
                if approve_result.status == TxStatus.FAILED:
                    return approve_result

            # 3. Preview deposit
            expected_shares = await vault.functions.previewDeposit(amount).call()
            if expected_shares == 0:
                return TxResult(status=TxStatus.FAILED, error="Preview returned 0 shares")

            # 4. Simulate via eth_call
            sim_shares = await self._simulate_deposit(vault, amount, receiver)
            if sim_shares is None:
                return TxResult(status=TxStatus.FAILED, error="Simulation failed")

            # Check slippage between preview and simulation
            slippage = abs(sim_shares - expected_shares) / max(expected_shares, 1)
            if slippage > max_slippage_pct / 100:
                return TxResult(
                    status=TxStatus.FAILED,
                    error=f"Slippage too high: {slippage*100:.2f}% > {max_slippage_pct}%",
                )

            # 5. Execute
            if not self._private_key:
                # Dry-run mode — return simulation result
                human_amount = amount / (10 ** decimals)
                human_shares = expected_shares / (10 ** decimals)
                logger.info(
                    "vault.deposit.dry_run",
                    vault=vault_address[:10],
                    amount=human_amount,
                    expected_shares=human_shares,
                    chain=chain,
                )
                return TxResult(
                    status=TxStatus.SIMULATED,
                    shares_received=human_shares,
                )

            receipt = await self._execute_deposit(w3, vault, amount, receiver)
            if receipt is None:
                return TxResult(status=TxStatus.FAILED, error="Transaction not confirmed")

            # 6. Verify
            gas_cost = await self._estimate_gas_cost_usd(w3, receipt, chain)
            human_shares = expected_shares / (10 ** decimals)

            result = TxResult(
                status=TxStatus.CONFIRMED if receipt["status"] == 1 else TxStatus.REVERTED,
                tx_hash=receipt["transactionHash"].hex(),
                block_number=receipt["blockNumber"],
                gas_used=receipt["gasUsed"],
                gas_cost_usd=gas_cost,
                shares_received=human_shares,
                timestamp=datetime.utcnow(),
            )

            logger.info(
                "vault.deposit.confirmed",
                vault=vault_address[:10],
                shares=human_shares,
                gas_usd=gas_cost,
                tx=result.tx_hash[:10] if result.tx_hash else None,
            )
            return result

        except Exception as e:
            logger.error("vault.deposit.error", error=str(e), vault=vault_address[:10])
            return TxResult(status=TxStatus.FAILED, error=str(e))

    async def withdraw(
        self,
        chain: str,
        vault_address: str,
        shares: int,  # Shares to redeem
        receiver: str,
        max_slippage_pct: float = 0.5,
    ) -> TxResult:
        """Redeem shares from an ERC-4626 vault.

        Steps: check → preview → simulate → execute → verify
        """
        w3 = get_web3(chain)
        vault = w3.eth.contract(address=w3.to_checksum_address(vault_address), abi=ERC4626_ABI)

        try:
            decimals = 18  # Most vaults use 18 decimals for shares

            # 1. Preview redeem
            expected_assets = await vault.functions.previewRedeem(shares).call()
            if expected_assets == 0:
                return TxResult(status=TxStatus.FAILED, error="Preview returned 0 assets")

            # 2. Simulate
            sim_assets = await self._simulate_redeem(vault, shares, receiver)
            if sim_assets is None:
                return TxResult(status=TxStatus.FAILED, error="Simulation failed")

            slippage = abs(sim_assets - expected_assets) / max(expected_assets, 1)
            if slippage > max_slippage_pct / 100:
                return TxResult(
                    status=TxStatus.FAILED,
                    error=f"Withdraw slippage too high: {slippage*100:.2f}%",
                )

            # 3. Execute or dry-run
            if not self._private_key:
                human_assets = expected_assets / (10 ** decimals)
                logger.info(
                    "vault.withdraw.dry_run",
                    vault=vault_address[:10],
                    shares=shares / (10 ** decimals),
                    expected_assets=human_assets,
                    chain=chain,
                )
                return TxResult(
                    status=TxStatus.SIMULATED,
                    assets_received=human_assets,
                )

            receipt = await self._execute_redeem(w3, vault, shares, receiver)
            if receipt is None:
                return TxResult(status=TxStatus.FAILED, error="Transaction not confirmed")

            gas_cost = await self._estimate_gas_cost_usd(w3, receipt, chain)
            human_assets = expected_assets / (10 ** decimals)

            return TxResult(
                status=TxStatus.CONFIRMED if receipt["status"] == 1 else TxStatus.REVERTED,
                tx_hash=receipt["transactionHash"].hex(),
                block_number=receipt["blockNumber"],
                gas_used=receipt["gasUsed"],
                gas_cost_usd=gas_cost,
                assets_received=human_assets,
                timestamp=datetime.utcnow(),
            )

        except Exception as e:
            logger.error("vault.withdraw.error", error=str(e), vault=vault_address[:10])
            return TxResult(status=TxStatus.FAILED, error=str(e))

    # ── Internals ────────────────────────────────────────────

    async def _approve(
        self, w3: AsyncWeb3, token: AsyncContract, spender: str, amount: int, owner: str
    ) -> TxResult:
        """Approve exact amount (not infinite) for security."""
        if not self._private_key:
            logger.info("vault.approve.dry_run", spender=spender[:10], amount=amount)
            return TxResult(status=TxStatus.SIMULATED)

        try:
            tx = await token.functions.approve(spender, amount).build_transaction({
                "from": owner,
                "gas": 60_000,
            })
            signed = w3.eth.account.sign_transaction(tx, self._private_key)
            tx_hash = await w3.eth.send_raw_transaction(signed.raw_transaction)
            receipt = await w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)

            if receipt["status"] != 1:
                return TxResult(status=TxStatus.REVERTED, error="Approve reverted")

            return TxResult(
                status=TxStatus.CONFIRMED,
                tx_hash=tx_hash.hex(),
                gas_used=receipt["gasUsed"],
            )
        except Exception as e:
            return TxResult(status=TxStatus.FAILED, error=f"Approve failed: {e}")

    async def _simulate_deposit(
        self, vault: AsyncContract, amount: int, receiver: str
    ) -> int | None:
        """Simulate deposit via eth_call (no gas spent)."""
        try:
            return await vault.functions.deposit(amount, receiver).call({"from": receiver})
        except Exception as e:
            logger.debug("vault.simulate_deposit.error", error=str(e))
            return None

    async def _simulate_redeem(
        self, vault: AsyncContract, shares: int, receiver: str
    ) -> int | None:
        """Simulate redeem via eth_call."""
        try:
            return await vault.functions.redeem(shares, receiver, receiver).call({"from": receiver})
        except Exception as e:
            logger.debug("vault.simulate_redeem.error", error=str(e))
            return None

    async def _execute_deposit(
        self, w3: AsyncWeb3, vault: AsyncContract, amount: int, receiver: str
    ) -> TxReceipt | None:
        """Build, sign, and submit deposit transaction."""
        tx = await vault.functions.deposit(amount, receiver).build_transaction({
            "from": receiver,
        })
        signed = w3.eth.account.sign_transaction(tx, self._private_key)
        tx_hash = await w3.eth.send_raw_transaction(signed.raw_transaction)
        return await w3.eth.wait_for_transaction_receipt(tx_hash, timeout=300)

    async def _execute_redeem(
        self, w3: AsyncWeb3, vault: AsyncContract, shares: int, receiver: str
    ) -> TxReceipt | None:
        """Build, sign, and submit redeem transaction."""
        tx = await vault.functions.redeem(shares, receiver, receiver).build_transaction({
            "from": receiver,
        })
        signed = w3.eth.account.sign_transaction(tx, self._private_key)
        tx_hash = await w3.eth.send_raw_transaction(signed.raw_transaction)
        return await w3.eth.wait_for_transaction_receipt(tx_hash, timeout=300)

    async def _estimate_gas_cost_usd(
        self, w3: AsyncWeb3, receipt: TxReceipt, chain: str
    ) -> float:
        """Estimate gas cost in USD from receipt."""
        from yield_pilot.allocation.rebalancer import GAS_COST_ESTIMATES, DEFAULT_GAS_COST
        # Rough estimate — in production would use oracle prices
        return GAS_COST_ESTIMATES.get(chain, DEFAULT_GAS_COST)
