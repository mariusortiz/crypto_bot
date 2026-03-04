"""Beefy Finance API collector — auto-compounding vaults across 37 chains."""

from __future__ import annotations

from datetime import datetime

import structlog

from yield_pilot.collectors.base import BaseCollector
from yield_pilot.config import settings
from yield_pilot.models import VaultSnapshot

logger = structlog.get_logger()

# Beefy chain names → canonical chain names
BEEFY_CHAIN_MAP = {
    "ethereum": "Ethereum",
    "arbitrum": "Arbitrum",
    "base": "Base",
    "optimism": "Optimism",
    "polygon": "Polygon",
    "bsc": "Binance",
    "avax": "Avalanche",
    "sonic": "Sonic",
    "fantom": "Fantom",
    "gnosis": "Gnosis",
    "linea": "Linea",
    "scroll": "Scroll",
    "zksync": "zkSync Era",
    "blast": "Blast",
    "mantle": "Mantle",
}


class BeefyCollector(BaseCollector):
    source_name = "beefy"

    async def collect(self) -> list[VaultSnapshot]:
        """Fetch vaults + APY from Beefy API, merge and normalize."""
        # Fetch vaults and APY breakdown in parallel
        vaults_raw, apy_data, tvl_data = await self._fetch_all()

        # Index APY and TVL by vault id
        apy_by_id: dict[str, dict] = {}
        if isinstance(apy_data, dict):
            apy_by_id = apy_data
        elif isinstance(apy_data, list):
            for entry in apy_data:
                if isinstance(entry, dict) and "id" in entry:
                    apy_by_id[entry["id"]] = entry

        tvl_by_id: dict[str, float] = {}
        if isinstance(tvl_data, dict):
            # TVL is nested: {chain_id: {vault_id: tvl_usd}}
            for chain_key, chain_tvls in tvl_data.items():
                if isinstance(chain_tvls, dict):
                    for vid, val in chain_tvls.items():
                        if isinstance(val, (int, float)) and val > 0:
                            tvl_by_id[vid] = float(val)
                elif isinstance(chain_tvls, (int, float)):
                    tvl_by_id[chain_key] = float(chain_tvls)

        vaults: list[VaultSnapshot] = []
        skipped = 0

        for raw_vault in vaults_raw:
            try:
                vault = self._normalize(raw_vault, apy_by_id, tvl_by_id)
                if vault and self._passes_filters(vault):
                    vaults.append(vault)
                else:
                    skipped += 1
            except Exception:
                skipped += 1

        logger.info(
            "beefy.collected",
            total_raw=len(vaults_raw),
            kept=len(vaults),
            skipped=skipped,
        )
        return vaults

    async def _fetch_all(self) -> tuple[list, dict | list, dict | list]:
        """Fetch vaults, APY breakdown, and TVL concurrently."""
        import asyncio

        base = settings.beefy_base_url
        results = await asyncio.gather(
            self._get_json(f"{base}/vaults"),
            self._get_json(f"{base}/apy/breakdown"),
            self._get_json(f"{base}/tvl"),
            return_exceptions=True,
        )

        vaults = results[0] if not isinstance(results[0], Exception) else []
        apy = results[1] if not isinstance(results[1], Exception) else {}
        tvl = results[2] if not isinstance(results[2], Exception) else {}

        return vaults, apy, tvl

    def _normalize(
        self,
        raw: dict,
        apy_by_id: dict[str, dict],
        tvl_by_id: dict[str, float],
    ) -> VaultSnapshot | None:
        vault_id = raw.get("id", "")
        if not vault_id:
            return None

        # Skip inactive vaults
        if raw.get("status") != "active":
            return None

        chain_raw = raw.get("chain") or raw.get("network") or ""
        chain = BEEFY_CHAIN_MAP.get(chain_raw.lower(), chain_raw.title())

        # Get APY data
        apy_info = apy_by_id.get(vault_id, {})
        total_apy = 0.0
        vault_apr = 0.0
        trading_apr = 0.0

        if isinstance(apy_info, dict):
            total_apy = (apy_info.get("totalApy") or 0.0) * 100  # Convert to %
            vault_apr = (apy_info.get("vaultApr") or 0.0) * 100
            trading_apr = (apy_info.get("tradingApr") or 0.0) * 100
        elif isinstance(apy_info, (int, float)):
            total_apy = float(apy_info) * 100

        tvl = tvl_by_id.get(vault_id, 0.0)

        # Build assets list
        assets = raw.get("assets") or []
        token_address = raw.get("tokenAddress") or ""

        return VaultSnapshot(
            vault_id=f"beefy:{vault_id}",
            source=self.source_name,
            chain=chain,
            protocol=f"beefy-{raw.get('platformId', 'unknown')}",
            address=raw.get("earnContractAddress", ""),
            name=f"Beefy {raw.get('name', vault_id)}",
            symbol=raw.get("token", ""),
            underlying_tokens=assets,
            # Yield
            apy_total=total_apy,
            apy_base=vault_apr,
            apy_reward=trading_apr if trading_apr > 0 else None,
            # Risk
            tvl_usd=tvl,
            exposure="multi" if len(assets) > 1 else "single",
            # Meta
            deposit_token=raw.get("token", ""),
            receipt_token=raw.get("earnedToken", ""),
            fees={"performance": 0.045},  # Beefy standard 4.5%
            updated_at=datetime.utcnow(),
        )

    def _passes_filters(self, vault: VaultSnapshot) -> bool:
        if vault.tvl_usd < settings.min_tvl_global:
            return False
        if vault.apy_total < settings.min_apy_global:
            return False
        if vault.apy_total > 10_000:
            return False
        return True
