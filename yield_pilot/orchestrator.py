"""Orchestrator — core loop that collects, scores, predicts, and manages the pipeline."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime

import structlog

from yield_pilot.collectors.defillama import DefiLlamaCollector
from yield_pilot.collectors.beefy import BeefyCollector
from yield_pilot.collectors.yearn import YearnCollector
from yield_pilot.config import RiskProfile, settings
from yield_pilot.db.repository import VaultRepository
from yield_pilot.db.session import async_session
from yield_pilot.models import PredictionSignal, VaultSnapshot
from yield_pilot.prediction.quantitative import QuantitativeEngine
from yield_pilot.prediction.signal_fusion import SignalFusion
from yield_pilot.scoring.engine import ScoringEngine

logger = structlog.get_logger()


class Orchestrator:
    """Runs the collect → predict → score → analyze pipeline."""

    def __init__(self):
        self.scoring_engine = ScoringEngine()
        self.quantitative_engine = QuantitativeEngine()
        self.signal_fusion = SignalFusion()
        self._vault_cache: list[VaultSnapshot] = []
        self._signal_cache: list[PredictionSignal] = []
        self._last_collect: datetime | None = None
        self._db_initialized = False

    async def _ensure_db(self) -> None:
        if not self._db_initialized:
            from yield_pilot.db.session import init_db
            await init_db()
            self._db_initialized = True

    async def run_collect(self) -> list[VaultSnapshot]:
        """Collect vaults from all sources, deduplicate, and store."""
        await self._ensure_db()
        t0 = time.monotonic()

        collectors = [
            DefiLlamaCollector(),
            BeefyCollector(),
            YearnCollector(),
        ]

        # Fetch from all sources concurrently
        results = await asyncio.gather(
            *[c.collect() for c in collectors],
            return_exceptions=True,
        )

        all_vaults: list[VaultSnapshot] = []
        for i, result in enumerate(results):
            source = collectors[i].source_name
            if isinstance(result, Exception):
                logger.error("orchestrator.collect_error", source=source, error=str(result))
                # Log failed run
                async with async_session() as session:
                    repo = VaultRepository(session)
                    await repo.log_collector_run(
                        source=source,
                        vaults_collected=0,
                        vaults_after_filter=0,
                        duration_ms=int((time.monotonic() - t0) * 1000),
                        error=str(result),
                    )
                continue

            all_vaults.extend(result)

            # Log successful run
            async with async_session() as session:
                repo = VaultRepository(session)
                await repo.log_collector_run(
                    source=source,
                    vaults_collected=len(result),
                    vaults_after_filter=len(result),
                    duration_ms=int((time.monotonic() - t0) * 1000),
                )

        # Close collectors
        for c in collectors:
            await c.close()

        # Deduplicate: prefer DefiLlama > Yearn > Beefy for overlapping vaults
        deduped = self._deduplicate(all_vaults)

        # Store snapshots
        async with async_session() as session:
            repo = VaultRepository(session)
            saved = await repo.save_snapshots(deduped)

        elapsed = time.monotonic() - t0
        self._vault_cache = deduped
        self._last_collect = datetime.utcnow()

        logger.info(
            "orchestrator.collect_complete",
            total_raw=len(all_vaults),
            deduped=len(deduped),
            saved=saved,
            elapsed_s=round(elapsed, 2),
        )

        return deduped

    async def run_predict(self) -> dict:
        """Run prediction engine on cached vaults — generates signals."""
        await self._ensure_db()
        t0 = time.monotonic()

        vaults = self._vault_cache
        if not vaults:
            async with async_session() as session:
                repo = VaultRepository(session)
                vaults = await repo.get_latest_snapshots()

        if not vaults:
            logger.warning("orchestrator.no_vaults_to_predict")
            return {"error": "No vault data. Run /collect first."}

        # 1. Quantitative predictions (mean-reversion, TVL-APY, regime)
        quant_signals = self.quantitative_engine.predict_all(vaults)

        # 2. Claude AI analysis (governance + incentives)
        ai_signals = []
        try:
            from yield_pilot.prediction.claude_analyzer import ClaudeAnalyzer
            analyzer = ClaudeAnalyzer()
            vault_dicts = [
                {
                    "vault_id": v.vault_id,
                    "apy_total": v.apy_total,
                    "apy_base": v.apy_base,
                    "apy_reward": v.apy_reward,
                    "tvl_usd": v.tvl_usd,
                    "protocol": v.protocol,
                }
                for v in vaults
            ]
            ai_signals = await analyzer.analyze_all(vault_dicts)
            await analyzer.close()
        except Exception as e:
            logger.warning("orchestrator.ai_prediction_error", error=str(e))

        # Combine all signals
        all_signals = quant_signals + ai_signals
        self._signal_cache = all_signals

        # Save signals to DB
        async with async_session() as session:
            repo = VaultRepository(session)
            await repo.save_signals(all_signals)
            await repo.cleanup_expired_signals()

        # Fuse signals into per-vault consensus
        fused = self.signal_fusion.fuse(all_signals)

        # Save fused predictions
        async with async_session() as session:
            repo = VaultRepository(session)
            await repo.save_fused_predictions(fused)

        elapsed = time.monotonic() - t0
        regime = self.quantitative_engine.current_regime

        result = {
            "total_signals": len(all_signals),
            "quantitative_signals": len(quant_signals),
            "ai_signals": len(ai_signals),
            "fused_predictions": len(fused),
            "regime": regime.to_dict() if regime else None,
            "top_bullish": [
                f.to_dict() for f in fused
                if f.direction == "bullish" and f.is_actionable
            ][:10],
            "top_bearish": [
                f.to_dict() for f in fused
                if f.direction == "bearish" and f.is_actionable
            ][:10],
            "elapsed_s": round(elapsed, 2),
        }

        logger.info(
            "orchestrator.predict_complete",
            signals=len(all_signals),
            fused=len(fused),
            regime=regime.regime if regime else "unknown",
            elapsed_s=round(elapsed, 2),
        )

        return result

    async def run_score(
        self,
        profile: RiskProfile = RiskProfile.BALANCED,
        deposit_amount_usd: float = 10_000,
    ) -> list[dict]:
        """Score all cached vaults for a given profile."""
        vaults = self._vault_cache
        if not vaults:
            # Load from DB
            async with async_session() as session:
                repo = VaultRepository(session)
                vaults = await repo.get_latest_snapshots()

        if not vaults:
            logger.warning("orchestrator.no_vaults_to_score")
            return []

        # Enhance scoring with prediction signals if available
        fused_map = {}
        if self._signal_cache:
            fused_predictions = self.signal_fusion.fuse(self._signal_cache)
            fused_map = {f.vault_id: f for f in fused_predictions}

        scores = self.scoring_engine.score_vaults(
            vaults, profile, deposit_amount_usd,
            prediction_signals=fused_map,
        )

        # Save scores
        async with async_session() as session:
            repo = VaultRepository(session)
            await repo.save_scores(scores, profile.value)

        # Merge vault data with scores for API response
        vault_map = {v.vault_id: v for v in vaults}
        merged = []
        for score in scores[:100]:  # Top 100
            vault = vault_map.get(score.vault_id)
            if vault:
                entry = {
                    "vault_id": vault.vault_id,
                    "name": vault.name,
                    "chain": vault.chain,
                    "protocol": vault.protocol,
                    "symbol": vault.symbol,
                    "apy_total": round(vault.apy_total, 2),
                    "apy_base": round(vault.apy_base, 2),
                    "apy_reward": round(vault.apy_reward, 2) if vault.apy_reward else None,
                    "tvl_usd": round(vault.tvl_usd, 0),
                    "is_stablecoin": vault.is_stablecoin,
                    "il_risk": vault.il_risk,
                    "prediction_class": vault.prediction_class,
                    "scores": {
                        "composite": score.composite_score,
                        "yield": score.yield_score,
                        "stability": score.stability_score,
                        "risk": score.risk_score,
                        "momentum": score.momentum_score,
                        "liquidity": score.liquidity_score,
                        "prediction": score.prediction_score,
                    },
                }
                # Add fused prediction if available
                fused = fused_map.get(vault.vault_id)
                if fused:
                    entry["prediction"] = fused.to_dict()
                merged.append(entry)

        logger.info(
            "orchestrator.score_complete",
            profile=profile.value,
            scored=len(scores),
            top_composite=scores[0].composite_score if scores else 0,
        )

        return merged

    async def run_allocate(
        self,
        profile: RiskProfile = RiskProfile.BALANCED,
        deposit_amount_usd: float = 10_000,
    ) -> dict:
        """Score vaults then compute optimal allocation."""
        from yield_pilot.allocation.optimizer import AllocationEngine

        vaults = self._vault_cache
        if not vaults:
            async with async_session() as session:
                repo = VaultRepository(session)
                vaults = await repo.get_latest_snapshots()

        if not vaults:
            return {"error": "No vault data. Run /collect first."}

        scores = self.scoring_engine.score_vaults(vaults, profile, deposit_amount_usd)
        engine = AllocationEngine()
        result = engine.optimize(vaults, scores, profile, deposit_amount_usd)

        return result.to_dict()

    async def run_degen_scan(self, deposit_amount_usd: float = 1_000) -> list[dict]:
        """Run degen scanner on cached vaults."""
        from yield_pilot.scoring.degen_scanner import DegenScanner

        vaults = self._vault_cache
        if not vaults:
            async with async_session() as session:
                repo = VaultRepository(session)
                vaults = await repo.get_latest_snapshots()

        scanner = DegenScanner()
        analyses = scanner.scan(vaults, deposit_amount_usd)
        return [a.to_dict() for a in analyses]

    async def run_full_cycle(
        self,
        profile: RiskProfile = RiskProfile.BALANCED,
        deposit_amount_usd: float = 10_000,
    ) -> dict:
        """Run complete collect → predict → score → allocate cycle."""
        vaults = await self.run_collect()
        predictions = await self.run_predict()
        scored = await self.run_score(profile, deposit_amount_usd)
        allocation = await self.run_allocate(profile, deposit_amount_usd)

        return {
            "collected_at": self._last_collect.isoformat() if self._last_collect else None,
            "total_vaults": len(vaults),
            "profile": profile.value,
            "predictions": {
                "total_signals": predictions.get("total_signals", 0),
                "regime": predictions.get("regime"),
            },
            "top_opportunities": scored[:20],
            "allocation": allocation,
            "stats": self._compute_market_stats(vaults),
        }

    def _deduplicate(self, vaults: list[VaultSnapshot]) -> list[VaultSnapshot]:
        """Remove duplicates across sources, keeping the best data source."""
        # Priority: defillama > yearn > beefy
        source_priority = {"defillama": 0, "yearn": 1, "beefy": 2}

        seen: dict[str, VaultSnapshot] = {}
        for vault in vaults:
            # Dedup key: normalize by protocol+chain+symbol
            dedup_key = f"{vault.protocol}:{vault.chain}:{vault.symbol}".lower()

            if dedup_key not in seen:
                seen[dedup_key] = vault
            else:
                existing = seen[dedup_key]
                # Keep the one with higher source priority (lower number)
                if source_priority.get(vault.source, 9) < source_priority.get(existing.source, 9):
                    seen[dedup_key] = vault

        return list(seen.values())

    def _compute_market_stats(self, vaults: list[VaultSnapshot]) -> dict:
        """Compute aggregate market statistics."""
        if not vaults:
            return {}

        apys = [v.apy_total for v in vaults]
        tvls = [v.tvl_usd for v in vaults]
        stables = [v for v in vaults if v.is_stablecoin]
        stable_apys = [v.apy_total for v in stables]

        chains = {}
        protocols = {}
        for v in vaults:
            chains[v.chain] = chains.get(v.chain, 0) + 1
            protocols[v.protocol] = protocols.get(v.protocol, 0) + 1

        import numpy as np
        apy_arr = np.array(apys)

        return {
            "total_vaults": len(vaults),
            "total_tvl_usd": sum(tvls),
            "apy_median": round(float(np.median(apy_arr)), 2),
            "apy_p25": round(float(np.percentile(apy_arr, 25)), 2),
            "apy_p75": round(float(np.percentile(apy_arr, 75)), 2),
            "apy_p95": round(float(np.percentile(apy_arr, 95)), 2),
            "stablecoin_vaults": len(stables),
            "stablecoin_median_apy": round(float(np.median(stable_apys)), 2) if stable_apys else 0,
            "chains_count": len(chains),
            "top_chains": sorted(chains.items(), key=lambda x: x[1], reverse=True)[:10],
            "protocols_count": len(protocols),
            "top_protocols": sorted(protocols.items(), key=lambda x: x[1], reverse=True)[:10],
        }
