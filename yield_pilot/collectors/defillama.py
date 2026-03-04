"""DefiLlama Yields API collector — primary data source (19k+ pools)."""

from __future__ import annotations

from datetime import datetime

import structlog

from yield_pilot.collectors.base import BaseCollector
from yield_pilot.config import settings
from yield_pilot.models import VaultSnapshot

logger = structlog.get_logger()


class DefiLlamaCollector(BaseCollector):
    source_name = "defillama"

    async def collect(self) -> list[VaultSnapshot]:
        """Fetch all pools from DefiLlama yields API."""
        raw = await self._get_json(f"{settings.defillama_base_url}/pools")

        if isinstance(raw, dict):
            pools = raw.get("data", [])
        else:
            pools = raw

        vaults: list[VaultSnapshot] = []
        skipped = 0

        for pool in pools:
            try:
                vault = self._normalize(pool)
                if vault and self._passes_global_filters(vault):
                    vaults.append(vault)
                else:
                    skipped += 1
            except Exception:
                logger.debug("defillama.parse_error", pool_id=pool.get("pool", "?"))
                skipped += 1

        logger.info(
            "defillama.collected",
            total_raw=len(pools),
            kept=len(vaults),
            skipped=skipped,
        )
        return vaults

    async def fetch_pool_history(self, pool_id: str) -> list[dict]:
        """Fetch historical APY/TVL for a specific pool."""
        data = await self._get_json(f"{settings.defillama_base_url}/chart/{pool_id}")
        if isinstance(data, dict):
            return data.get("data", [])
        return data if isinstance(data, list) else []

    def _normalize(self, pool: dict) -> VaultSnapshot | None:
        """Convert a DefiLlama pool dict to VaultSnapshot."""
        apy = pool.get("apy")
        tvl = pool.get("tvlUsd")

        if apy is None or tvl is None:
            return None

        # Extract predictions
        predictions = pool.get("predictions") or {}

        # Build underlying tokens list
        underlying = pool.get("underlyingTokens") or []
        if isinstance(underlying, list):
            underlying = [t for t in underlying if t and t != "0x0000000000000000000000000000000000000000"]

        return VaultSnapshot(
            vault_id=pool["pool"],
            source=self.source_name,
            chain=pool.get("chain", "Unknown"),
            protocol=pool.get("project", "Unknown"),
            name=f"{pool.get('project', '?')} {pool.get('symbol', '?')}",
            symbol=pool.get("symbol", ""),
            underlying_tokens=underlying,
            # Yield
            apy_total=apy,
            apy_base=pool.get("apyBase") or 0.0,
            apy_reward=pool.get("apyReward"),
            apy_7d=pool.get("apyBase7d"),
            apy_30d=pool.get("apyMean30d"),
            apy_trend_1d=pool.get("apyPct1D"),
            apy_trend_7d=pool.get("apyPct7D"),
            apy_trend_30d=pool.get("apyPct30D"),
            # Statistics
            mu=pool.get("mu"),
            sigma=pool.get("sigma"),
            prediction_class=predictions.get("predictedClass"),
            prediction_probability=predictions.get("predictedProbability"),
            # Risk
            tvl_usd=tvl,
            il_risk=pool.get("ilRisk", "no") or "no",
            exposure=pool.get("exposure", "single") or "single",
            is_stablecoin=bool(pool.get("stablecoin")),
            # Meta
            pool_meta=pool.get("poolMeta"),
            updated_at=datetime.utcnow(),
        )

    def _passes_global_filters(self, vault: VaultSnapshot) -> bool:
        """Apply global minimum filters to reduce noise."""
        if vault.tvl_usd < settings.min_tvl_global:
            return False
        if vault.apy_total < settings.min_apy_global:
            return False
        if vault.apy_total > 10_000:  # Likely data error
            return False
        return True
