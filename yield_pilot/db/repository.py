"""Data access layer — read/write vault snapshots, scores, positions."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select, func, delete
from sqlalchemy.ext.asyncio import AsyncSession

from yield_pilot.db.models import (
    VaultSnapshotDB, VaultScoreDB, CollectorRunDB,
    PredictionSignalDB, FusedPredictionDB,
)
from yield_pilot.models import PredictionSignal, VaultSnapshot, VaultScore


class VaultRepository:
    """Persistence operations for vault data."""

    def __init__(self, session: AsyncSession):
        self.session = session

    # ── Snapshots ──────────────────────────────────────────────

    async def save_snapshots(self, vaults: list[VaultSnapshot]) -> int:
        """Bulk save vault snapshots."""
        now = datetime.utcnow()
        records = [
            VaultSnapshotDB(
                vault_id=v.vault_id,
                source=v.source,
                chain=v.chain,
                protocol=v.protocol,
                address=v.address,
                name=v.name,
                symbol=v.symbol,
                underlying_tokens=v.underlying_tokens,
                apy_total=v.apy_total,
                apy_base=v.apy_base,
                apy_reward=v.apy_reward,
                apy_1d=v.apy_1d,
                apy_7d=v.apy_7d,
                apy_30d=v.apy_30d,
                apy_trend_1d=v.apy_trend_1d,
                apy_trend_7d=v.apy_trend_7d,
                apy_trend_30d=v.apy_trend_30d,
                mu=v.mu,
                sigma=v.sigma,
                prediction_class=v.prediction_class,
                prediction_probability=v.prediction_probability,
                tvl_usd=v.tvl_usd,
                il_risk=v.il_risk,
                exposure=v.exposure,
                is_stablecoin=v.is_stablecoin,
                erc4626_compliant=v.erc4626_compliant,
                pool_meta=v.pool_meta,
                fees=v.fees,
                snapshot_at=now,
            )
            for v in vaults
        ]
        self.session.add_all(records)
        await self.session.commit()
        return len(records)

    async def get_latest_snapshots(self) -> list[VaultSnapshot]:
        """Get the most recent snapshot for each vault."""
        # Subquery: max snapshot_at per vault_id
        subq = (
            select(
                VaultSnapshotDB.vault_id,
                func.max(VaultSnapshotDB.snapshot_at).label("max_time"),
            )
            .group_by(VaultSnapshotDB.vault_id)
            .subquery()
        )

        query = (
            select(VaultSnapshotDB)
            .join(
                subq,
                (VaultSnapshotDB.vault_id == subq.c.vault_id)
                & (VaultSnapshotDB.snapshot_at == subq.c.max_time),
            )
        )

        result = await self.session.execute(query)
        rows = result.scalars().all()

        return [self._db_to_snapshot(row) for row in rows]

    async def get_vault_history(
        self, vault_id: str, days: int = 30
    ) -> list[VaultSnapshot]:
        """Get historical snapshots for a vault."""
        since = datetime.utcnow() - timedelta(days=days)
        query = (
            select(VaultSnapshotDB)
            .where(
                VaultSnapshotDB.vault_id == vault_id,
                VaultSnapshotDB.snapshot_at >= since,
            )
            .order_by(VaultSnapshotDB.snapshot_at)
        )
        result = await self.session.execute(query)
        return [self._db_to_snapshot(row) for row in result.scalars().all()]

    async def cleanup_old_snapshots(self, keep_days: int = 90) -> int:
        """Delete snapshots older than keep_days."""
        cutoff = datetime.utcnow() - timedelta(days=keep_days)
        result = await self.session.execute(
            delete(VaultSnapshotDB).where(VaultSnapshotDB.snapshot_at < cutoff)
        )
        await self.session.commit()
        return result.rowcount

    # ── Scores ─────────────────────────────────────────────────

    async def save_scores(self, scores: list[VaultScore], profile: str) -> int:
        """Save computed scores for a profile."""
        now = datetime.utcnow()
        records = [
            VaultScoreDB(
                vault_id=s.vault_id,
                profile=profile,
                yield_score=s.yield_score,
                stability_score=s.stability_score,
                risk_score=s.risk_score,
                momentum_score=s.momentum_score,
                liquidity_score=s.liquidity_score,
                prediction_score=s.prediction_score,
                composite_score=s.composite_score,
                details=s.details,
                computed_at=now,
            )
            for s in scores
        ]
        self.session.add_all(records)
        await self.session.commit()
        return len(records)

    async def get_top_scores(
        self, profile: str, limit: int = 50
    ) -> list[VaultScore]:
        """Get top-scored vaults for a profile (latest computation)."""
        subq = (
            select(func.max(VaultScoreDB.computed_at).label("max_time"))
            .where(VaultScoreDB.profile == profile)
            .scalar_subquery()
        )

        query = (
            select(VaultScoreDB)
            .where(
                VaultScoreDB.profile == profile,
                VaultScoreDB.computed_at == subq,
            )
            .order_by(VaultScoreDB.composite_score.desc())
            .limit(limit)
        )
        result = await self.session.execute(query)
        return [self._db_to_score(row) for row in result.scalars().all()]

    # ── Collector Runs ─────────────────────────────────────────

    async def log_collector_run(
        self,
        source: str,
        vaults_collected: int,
        vaults_after_filter: int,
        duration_ms: int,
        error: str | None = None,
    ) -> None:
        run = CollectorRunDB(
            source=source,
            vaults_collected=vaults_collected,
            vaults_after_filter=vaults_after_filter,
            duration_ms=duration_ms,
            error=error,
        )
        self.session.add(run)
        await self.session.commit()

    # ── Prediction Signals ─────────────────────────────────────

    async def save_signals(self, signals: list[PredictionSignal]) -> int:
        """Save prediction signals."""
        records = [
            PredictionSignalDB(
                source=s.source,
                vault_id=s.vault_id,
                direction=s.direction,
                confidence=s.confidence,
                magnitude=s.magnitude,
                timeline=s.timeline,
                reasoning=s.reasoning,
                expires_at=s.expires_at,
            )
            for s in signals
        ]
        self.session.add_all(records)
        await self.session.commit()
        return len(records)

    async def get_active_signals(
        self, vault_id: str | None = None
    ) -> list[PredictionSignal]:
        """Get non-expired signals, optionally filtered by vault."""
        now = datetime.utcnow()
        query = select(PredictionSignalDB).where(
            PredictionSignalDB.expires_at > now
        )
        if vault_id:
            query = query.where(PredictionSignalDB.vault_id == vault_id)
        query = query.order_by(PredictionSignalDB.created_at.desc())

        result = await self.session.execute(query)
        return [
            PredictionSignal(
                source=row.source,
                vault_id=row.vault_id,
                direction=row.direction,
                confidence=row.confidence,
                magnitude=row.magnitude,
                timeline=row.timeline,
                reasoning=row.reasoning,
                expires_at=row.expires_at,
            )
            for row in result.scalars().all()
        ]

    async def save_fused_predictions(self, predictions: list) -> int:
        """Save fused prediction consensus results."""
        records = [
            FusedPredictionDB(
                vault_id=p.vault_id,
                score=p.score,
                direction=p.direction,
                confidence=p.confidence,
                num_signals=p.num_signals,
                sources=p.sources,
                top_reasoning=p.top_reasoning,
            )
            for p in predictions
        ]
        self.session.add_all(records)
        await self.session.commit()
        return len(records)

    async def cleanup_expired_signals(self) -> int:
        """Remove expired prediction signals."""
        now = datetime.utcnow()
        result = await self.session.execute(
            delete(PredictionSignalDB).where(PredictionSignalDB.expires_at < now)
        )
        await self.session.commit()
        return result.rowcount

    # ── Helpers ─────────────────────────────────────────────────

    @staticmethod
    def _db_to_snapshot(row: VaultSnapshotDB) -> VaultSnapshot:
        return VaultSnapshot(
            vault_id=row.vault_id,
            source=row.source,
            chain=row.chain,
            protocol=row.protocol,
            address=row.address,
            name=row.name,
            symbol=row.symbol,
            underlying_tokens=row.underlying_tokens or [],
            apy_total=row.apy_total,
            apy_base=row.apy_base,
            apy_reward=row.apy_reward,
            apy_1d=row.apy_1d,
            apy_7d=row.apy_7d,
            apy_30d=row.apy_30d,
            apy_trend_1d=row.apy_trend_1d,
            apy_trend_7d=row.apy_trend_7d,
            apy_trend_30d=row.apy_trend_30d,
            mu=row.mu,
            sigma=row.sigma,
            prediction_class=row.prediction_class,
            prediction_probability=row.prediction_probability,
            tvl_usd=row.tvl_usd,
            il_risk=row.il_risk,
            exposure=row.exposure,
            is_stablecoin=row.is_stablecoin,
            erc4626_compliant=row.erc4626_compliant,
            pool_meta=row.pool_meta,
            fees=row.fees or {},
            updated_at=row.snapshot_at,
        )

    @staticmethod
    def _db_to_score(row: VaultScoreDB) -> VaultScore:
        return VaultScore(
            vault_id=row.vault_id,
            yield_score=row.yield_score,
            stability_score=row.stability_score,
            risk_score=row.risk_score,
            momentum_score=row.momentum_score,
            liquidity_score=row.liquidity_score,
            prediction_score=row.prediction_score,
            composite_score=row.composite_score,
            details=row.details or {},
            computed_at=row.computed_at,
        )
