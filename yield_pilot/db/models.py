"""SQLAlchemy database models for YieldPilot."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    JSON,
    Index,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class VaultSnapshotDB(Base):
    """Hourly snapshots of vault data."""

    __tablename__ = "vault_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    vault_id = Column(String(255), nullable=False, index=True)
    source = Column(String(50), nullable=False)
    chain = Column(String(100), nullable=False, index=True)
    protocol = Column(String(100), nullable=False, index=True)
    address = Column(String(255), default="")
    name = Column(String(500), nullable=False)
    symbol = Column(String(100), nullable=False)
    underlying_tokens = Column(JSON, default=list)

    # Yield
    apy_total = Column(Float, nullable=False, index=True)
    apy_base = Column(Float, default=0.0)
    apy_reward = Column(Float, nullable=True)
    apy_1d = Column(Float, nullable=True)
    apy_7d = Column(Float, nullable=True)
    apy_30d = Column(Float, nullable=True)
    apy_trend_1d = Column(Float, nullable=True)
    apy_trend_7d = Column(Float, nullable=True)
    apy_trend_30d = Column(Float, nullable=True)

    # Statistics
    mu = Column(Float, nullable=True)
    sigma = Column(Float, nullable=True)
    prediction_class = Column(String(50), nullable=True)
    prediction_probability = Column(Float, nullable=True)

    # Risk
    tvl_usd = Column(Float, default=0.0, index=True)
    il_risk = Column(String(10), default="no")
    exposure = Column(String(20), default="single")
    is_stablecoin = Column(Boolean, default=False)

    # Meta
    erc4626_compliant = Column(Boolean, default=False)
    pool_meta = Column(Text, nullable=True)
    fees = Column(JSON, default=dict)

    # Timestamps
    snapshot_at = Column(DateTime, default=datetime.utcnow, index=True)

    __table_args__ = (
        Index("ix_vault_snapshots_vault_time", "vault_id", "snapshot_at"),
        Index("ix_vault_snapshots_chain_apy", "chain", "apy_total"),
    )


class VaultScoreDB(Base):
    """Computed scores for vaults."""

    __tablename__ = "vault_scores"

    id = Column(Integer, primary_key=True, autoincrement=True)
    vault_id = Column(String(255), nullable=False, index=True)
    profile = Column(String(50), nullable=False, index=True)

    yield_score = Column(Float, default=0.0)
    stability_score = Column(Float, default=0.0)
    risk_score = Column(Float, default=0.0)
    momentum_score = Column(Float, default=0.0)
    liquidity_score = Column(Float, default=0.0)
    prediction_score = Column(Float, default=0.0)
    composite_score = Column(Float, default=0.0, index=True)

    details = Column(JSON, default=dict)
    computed_at = Column(DateTime, default=datetime.utcnow, index=True)

    __table_args__ = (
        Index("ix_vault_scores_profile_composite", "profile", "composite_score"),
    )


class PositionDB(Base):
    """Tracked positions in vaults."""

    __tablename__ = "positions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    position_id = Column(String(255), unique=True, nullable=False)
    vault_id = Column(String(255), nullable=False, index=True)
    chain = Column(String(100), nullable=False)
    protocol = Column(String(100), nullable=False)
    vault_name = Column(String(500), default="")

    deposited_amount = Column(Float, default=0.0)
    deposited_usd = Column(Float, default=0.0)
    current_usd = Column(Float, default=0.0)
    shares = Column(Float, default=0.0)
    allocation_pct = Column(Float, default=0.0)

    entry_apy = Column(Float, default=0.0)
    current_apy = Column(Float, default=0.0)
    earned_usd = Column(Float, default=0.0)

    status = Column(String(20), default="active", index=True)
    is_degen = Column(Boolean, default=False)
    entry_at = Column(DateTime, default=datetime.utcnow)
    exit_at = Column(DateTime, nullable=True)
    exit_reason = Column(String(255), nullable=True)

    tp1_triggered = Column(Boolean, default=False)
    tp2_triggered = Column(Boolean, default=False)


class PredictionSignalDB(Base):
    """Prediction signals from all sources."""

    __tablename__ = "prediction_signals"

    id = Column(Integer, primary_key=True, autoincrement=True)
    source = Column(String(50), nullable=False, index=True)  # quantitative, governance, incentive, tvl_flow
    vault_id = Column(String(255), nullable=False, index=True)
    direction = Column(String(20), nullable=False)  # bullish, bearish, neutral
    confidence = Column(Float, nullable=False)
    magnitude = Column(String(20), nullable=False)
    timeline = Column(String(20), nullable=False)
    reasoning = Column(Text, nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)

    __table_args__ = (
        Index("ix_signals_vault_source", "vault_id", "source"),
        Index("ix_signals_active", "expires_at", "vault_id"),
    )


class FusedPredictionDB(Base):
    """Fused prediction consensus per vault."""

    __tablename__ = "fused_predictions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    vault_id = Column(String(255), nullable=False, index=True)
    score = Column(Float, nullable=False)  # [-1, 1]
    direction = Column(String(20), nullable=False)
    confidence = Column(Float, nullable=False)
    num_signals = Column(Integer, default=0)
    sources = Column(JSON, default=list)
    top_reasoning = Column(Text, default="")
    computed_at = Column(DateTime, default=datetime.utcnow, index=True)


class CollectorRunDB(Base):
    """Track collector run history for monitoring."""

    __tablename__ = "collector_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    source = Column(String(50), nullable=False)
    vaults_collected = Column(Integer, default=0)
    vaults_after_filter = Column(Integer, default=0)
    duration_ms = Column(Integer, default=0)
    error = Column(Text, nullable=True)
    run_at = Column(DateTime, default=datetime.utcnow, index=True)
