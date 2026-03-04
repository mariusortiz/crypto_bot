"""YieldPilot configuration — profiles, thresholds, API settings."""

from __future__ import annotations

from enum import Enum
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings


class RiskProfile(str, Enum):
    CONSERVATIVE = "conservative"
    BALANCED = "balanced"
    AGGRESSIVE = "aggressive"
    DEGEN = "degen"


class ProfileWeights(BaseModel):
    """Scoring dimension weights per risk profile."""

    yield_w: float = Field(alias="yield")
    stability: float
    risk: float
    momentum: float
    liquidity: float
    prediction: float


class ProfileConstraints(BaseModel):
    """Allocation constraints per risk profile."""

    risk_aversion: float  # λ in the optimization
    max_allocation_per_vault: float
    max_chain_pct: float
    max_protocol_pct: float
    min_vaults: int
    max_vaults: int
    min_tvl: float
    min_risk_score: float
    stablecoin_min_pct: float
    yield_stacking: str  # "none", "partial", "full", "multi"
    cross_chain: bool
    apy_target_label: str


PROFILE_WEIGHTS: dict[RiskProfile, ProfileWeights] = {
    RiskProfile.CONSERVATIVE: ProfileWeights(
        **{"yield": 0.15, "stability": 0.30, "risk": 0.30,
           "momentum": 0.05, "liquidity": 0.15, "prediction": 0.05}
    ),
    RiskProfile.BALANCED: ProfileWeights(
        **{"yield": 0.25, "stability": 0.20, "risk": 0.20,
           "momentum": 0.10, "liquidity": 0.10, "prediction": 0.15}
    ),
    RiskProfile.AGGRESSIVE: ProfileWeights(
        **{"yield": 0.30, "stability": 0.10, "risk": 0.10,
           "momentum": 0.15, "liquidity": 0.05, "prediction": 0.30}
    ),
    RiskProfile.DEGEN: ProfileWeights(
        **{"yield": 0.20, "stability": 0.00, "risk": 0.00,
           "momentum": 0.25, "liquidity": 0.05, "prediction": 0.50}
    ),
}

PROFILE_CONSTRAINTS: dict[RiskProfile, ProfileConstraints] = {
    RiskProfile.CONSERVATIVE: ProfileConstraints(
        risk_aversion=2.0,
        max_allocation_per_vault=0.40,
        max_chain_pct=0.50,
        max_protocol_pct=0.40,
        min_vaults=4,
        max_vaults=8,
        min_tvl=10_000_000,
        min_risk_score=60,
        stablecoin_min_pct=0.50,
        yield_stacking="none",
        cross_chain=False,
        apy_target_label="5-10%",
    ),
    RiskProfile.BALANCED: ProfileConstraints(
        risk_aversion=1.0,
        max_allocation_per_vault=0.50,
        max_chain_pct=0.60,
        max_protocol_pct=0.50,
        min_vaults=3,
        max_vaults=6,
        min_tvl=2_000_000,
        min_risk_score=40,
        stablecoin_min_pct=0.20,
        yield_stacking="partial",
        cross_chain=True,
        apy_target_label="10-20%",
    ),
    RiskProfile.AGGRESSIVE: ProfileConstraints(
        risk_aversion=0.3,
        max_allocation_per_vault=0.70,
        max_chain_pct=0.80,
        max_protocol_pct=0.70,
        min_vaults=1,
        max_vaults=5,
        min_tvl=500_000,
        min_risk_score=20,
        stablecoin_min_pct=0.0,
        yield_stacking="full",
        cross_chain=True,
        apy_target_label="20%+",
    ),
    RiskProfile.DEGEN: ProfileConstraints(
        risk_aversion=0.05,
        max_allocation_per_vault=0.25,
        max_chain_pct=1.0,
        max_protocol_pct=0.40,
        min_vaults=5,
        max_vaults=15,
        min_tvl=50_000,
        min_risk_score=0,
        stablecoin_min_pct=0.0,
        yield_stacking="multi",
        cross_chain=True,
        apy_target_label="50-500%+",
    ),
}


class DegenConfig(BaseModel):
    """Degen-mode specific settings."""

    core_safe_pct: float = 0.40
    degen_bucket_pct: float = 0.60
    max_per_vault_pct: float = 0.08
    min_vaults_degen: int = 5
    max_vaults_degen: int = 15
    rebalance_frequency_hours: int = 4
    # Discovery filters
    min_apy: float = 100.0
    max_age_days: int = 30
    min_tvl: float = 50_000
    max_tvl: float = 10_000_000
    # Exit rules
    take_profit_2x: float = 0.50
    take_profit_5x: float = 0.75
    stop_loss_pct: float = 0.40
    apy_collapse_exit: float = 0.30
    tvl_exodus_exit: float = 0.50
    max_hold_days: int = 14


class Settings(BaseSettings):
    """Global application settings (from env vars)."""

    model_config = {"env_prefix": "YP_", "env_file": ".env"}

    # Database
    database_url: str = "sqlite+aiosqlite:///yield_pilot.db"

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # APIs
    anthropic_api_key: str = ""
    vaults_fyi_api_key: str = ""

    # Data collection
    defillama_base_url: str = "https://yields.llama.fi"
    beefy_base_url: str = "https://api.beefy.finance"
    yearn_base_url: str = "https://ydaemon.yearn.fi"

    # Collector intervals (seconds)
    collect_interval_defillama: int = 900  # 15 min
    collect_interval_beefy: int = 1800  # 30 min
    collect_interval_yearn: int = 1800  # 30 min
    scoring_interval: int = 3600  # 1h
    orchestrator_interval: int = 3600  # 1h

    # Defaults
    default_profile: RiskProfile = RiskProfile.BALANCED
    min_tvl_global: float = 500_000
    min_apy_global: float = 0.5

    # Risk hard limits (non-overridable)
    max_single_vault_pct: float = 0.70
    max_single_chain_pct: float = 0.80
    max_single_protocol_pct: float = 0.70
    max_daily_rebalance_ops: int = 10
    max_gas_spend_daily_pct: float = 0.02
    emergency_tvl_drop_pct: float = 0.30
    emergency_apy_drop_factor: float = 0.50

    # Degen
    degen: DegenConfig = DegenConfig()


settings = Settings()
