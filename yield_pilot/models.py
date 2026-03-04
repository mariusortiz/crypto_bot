"""Core data models for YieldPilot."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from pydantic import BaseModel, Field


class Chain(str, Enum):
    ETHEREUM = "Ethereum"
    ARBITRUM = "Arbitrum"
    BASE = "Base"
    OPTIMISM = "Optimism"
    POLYGON = "Polygon"
    BSC = "Binance"
    AVALANCHE = "Avalanche"
    SONIC = "Sonic"
    FANTOM = "Fantom"
    GNOSIS = "Gnosis"
    LINEA = "Linea"
    SCROLL = "Scroll"
    ZKSYNC = "zkSync Era"
    BLAST = "Blast"
    MANTLE = "Mantle"
    OTHER = "Other"

    @classmethod
    def _missing_(cls, value: object) -> Chain:
        """Map unknown chains to OTHER, case-insensitive match for known ones."""
        if isinstance(value, str):
            for member in cls:
                if member.value.lower() == value.lower():
                    return member
        return cls.OTHER


class VaultSnapshot(BaseModel):
    """Normalized vault data from any source."""

    # Identity
    vault_id: str  # DefiLlama pool UUID or chain:protocol:address
    source: str  # "defillama", "beefy", "yearn"
    chain: str
    protocol: str
    address: str = ""
    name: str
    symbol: str
    underlying_tokens: list[str] = Field(default_factory=list)

    # Yield
    apy_total: float = 0.0
    apy_base: float = 0.0
    apy_reward: float | None = None
    apy_1d: float | None = None
    apy_7d: float | None = None
    apy_30d: float | None = None
    apy_trend_1d: float | None = None  # % change
    apy_trend_7d: float | None = None
    apy_trend_30d: float | None = None

    # Statistics (DefiLlama)
    mu: float | None = None  # Mean return
    sigma: float | None = None  # Volatility
    prediction_class: str | None = None  # "Stable/Up", "Down", etc.
    prediction_probability: float | None = None  # 0-100

    # Risk
    tvl_usd: float = 0.0
    tvl_trend_7d: float | None = None  # % change in TVL
    il_risk: str = "no"  # "no", "yes"
    exposure: str = "single"  # "single", "multi"
    is_stablecoin: bool = False

    # Metadata
    erc4626_compliant: bool = False
    deposit_token: str = ""
    receipt_token: str = ""
    has_lock: bool = False
    lock_duration_seconds: int = 0
    min_deposit: float = 0.0
    fees: dict = Field(default_factory=dict)  # {deposit: %, withdraw: %, performance: %}
    pool_meta: str | None = None  # Extra info (e.g. "0.01% fee tier")

    # Timestamps
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    first_seen_at: datetime | None = None

    @property
    def age_days(self) -> float | None:
        if self.first_seen_at:
            return (datetime.utcnow() - self.first_seen_at).total_seconds() / 86400
        return None

    @property
    def apy_reward_pct(self) -> float:
        """Percentage of total APY that comes from rewards/incentives."""
        if self.apy_total and self.apy_reward:
            return self.apy_reward / self.apy_total
        return 0.0


class VaultScore(BaseModel):
    """Composite score for a vault across all dimensions."""

    vault_id: str

    # Individual scores (0-100)
    yield_score: float = 0.0
    stability_score: float = 0.0
    risk_score: float = 0.0
    momentum_score: float = 0.0
    liquidity_score: float = 0.0
    prediction_score: float = 0.0

    # Composite (weighted by profile)
    composite_score: float = 0.0

    # Debug
    details: dict = Field(default_factory=dict)
    computed_at: datetime = Field(default_factory=datetime.utcnow)


class PositionStatus(str, Enum):
    ACTIVE = "active"
    EXITING = "exiting"
    CLOSED = "closed"
    RUGGED = "rugged"


class Position(BaseModel):
    """A tracked position in a vault."""

    position_id: str
    vault_id: str
    chain: str
    protocol: str
    vault_name: str

    # Allocation
    deposited_amount: float  # In deposit token
    deposited_usd: float  # USD value at entry
    current_usd: float = 0.0  # Current USD value
    shares: float = 0.0  # Vault shares received
    allocation_pct: float = 0.0  # % of total portfolio

    # Yield tracking
    entry_apy: float = 0.0
    current_apy: float = 0.0
    earned_usd: float = 0.0

    # Metadata
    status: PositionStatus = PositionStatus.ACTIVE
    is_degen: bool = False
    entry_at: datetime = Field(default_factory=datetime.utcnow)
    exit_at: datetime | None = None
    exit_reason: str | None = None

    # Take-profit tracking (degen)
    tp1_triggered: bool = False  # +100%
    tp2_triggered: bool = False  # +400%

    @property
    def pnl_usd(self) -> float:
        return self.current_usd - self.deposited_usd

    @property
    def pnl_pct(self) -> float:
        if self.deposited_usd == 0:
            return 0.0
        return (self.current_usd - self.deposited_usd) / self.deposited_usd

    @property
    def hold_days(self) -> float:
        end = self.exit_at or datetime.utcnow()
        return (end - self.entry_at).total_seconds() / 86400


class PredictionSignal(BaseModel):
    """A prediction about a vault's future yield direction."""

    source: str  # "quantitative", "governance", "incentive", "tvl_flow"
    vault_id: str
    direction: str  # "bullish", "bearish", "neutral"
    confidence: float  # 0.0 - 1.0
    magnitude: str  # "low", "medium", "high"
    timeline: str  # "hours", "days", "weeks"
    reasoning: str
    expires_at: datetime

    @property
    def is_expired(self) -> bool:
        return datetime.utcnow() > self.expires_at

    @property
    def direction_multiplier(self) -> float:
        return {"bullish": 1.0, "neutral": 0.0, "bearish": -1.0}.get(self.direction, 0.0)


class RebalanceOp(BaseModel):
    """A single rebalance operation (move funds from A to B)."""

    from_vault_id: str | None  # None = fresh deposit
    to_vault_id: str | None  # None = withdrawal to wallet
    amount_usd: float
    from_chain: str | None = None
    to_chain: str | None = None
    estimated_gas_usd: float = 0.0
    estimated_slippage_pct: float = 0.0
    estimated_bridge_cost_usd: float = 0.0
    reason: str = ""


class PortfolioState(BaseModel):
    """Current state of the user's portfolio."""

    total_usd: float = 0.0
    deployed_usd: float = 0.0
    idle_usd: float = 0.0
    positions: list[Position] = Field(default_factory=list)
    weighted_apy: float = 0.0
    total_earned_usd: float = 0.0

    # Degen breakdown
    core_safe_usd: float = 0.0
    degen_bucket_usd: float = 0.0
    degen_positions_count: int = 0

    updated_at: datetime = Field(default_factory=datetime.utcnow)

    @property
    def pnl_usd(self) -> float:
        return sum(p.pnl_usd for p in self.positions)

    @property
    def active_positions(self) -> list[Position]:
        return [p for p in self.positions if p.status == PositionStatus.ACTIVE]
