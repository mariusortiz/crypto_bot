"""Yearn Finance yDaemon collector — Yearn V2/V3 vaults with rich APR data."""

from __future__ import annotations

import asyncio
from datetime import datetime

import structlog

from yield_pilot.collectors.base import BaseCollector
from yield_pilot.config import settings
from yield_pilot.models import VaultSnapshot

logger = structlog.get_logger()

# Yearn chain IDs → canonical chain names
YEARN_CHAINS = {
    1: "Ethereum",
    10: "Optimism",
    137: "Polygon",
    250: "Fantom",
    8453: "Base",
    42161: "Arbitrum",
}


class YearnCollector(BaseCollector):
    source_name = "yearn"

    async def collect(self) -> list[VaultSnapshot]:
        """Fetch vaults from all supported Yearn chains."""
        tasks = [
            self._fetch_chain(chain_id, chain_name)
            for chain_id, chain_name in YEARN_CHAINS.items()
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        vaults: list[VaultSnapshot] = []
        for result in results:
            if isinstance(result, Exception):
                logger.warning("yearn.chain_error", error=str(result))
                continue
            vaults.extend(result)

        logger.info("yearn.collected", total=len(vaults))
        return vaults

    async def _fetch_chain(self, chain_id: int, chain_name: str) -> list[VaultSnapshot]:
        """Fetch all vaults for a single chain."""
        try:
            raw_vaults = await self._get_json(
                f"{settings.yearn_base_url}/{chain_id}/vaults/all"
            )
        except Exception as e:
            logger.warning("yearn.fetch_error", chain=chain_name, error=str(e))
            return []

        if not isinstance(raw_vaults, list):
            return []

        vaults: list[VaultSnapshot] = []
        for raw in raw_vaults:
            try:
                vault = self._normalize(raw, chain_name)
                if vault and self._passes_filters(vault):
                    vaults.append(vault)
            except Exception:
                continue

        return vaults

    def _normalize(self, raw: dict, chain_name: str) -> VaultSnapshot | None:
        address = raw.get("address", "")
        if not address:
            return None

        # Skip retired/migration vaults
        details = raw.get("details") or {}
        if details.get("isRetired"):
            return None

        # Token info
        token_info = raw.get("token") or {}
        symbol = token_info.get("symbol", raw.get("symbol", ""))

        # TVL
        tvl_info = raw.get("tvl") or {}
        tvl = tvl_info.get("tvl", 0.0)
        if tvl is None:
            tvl = 0.0

        # APR extraction
        apr_info = raw.get("apr") or {}
        points = apr_info.get("points") or {}
        forward = apr_info.get("forwardAPR") or {}

        net_apr = apr_info.get("netAPR") or 0.0
        # Convert APR to APY (approximate: APY ≈ APR for low rates, compound for higher)
        apy_total = self._apr_to_apy(net_apr) * 100

        # Forward APR (projected)
        forward_apr = forward.get("netAPR") or 0.0
        forward_apy = self._apr_to_apy(forward_apr) * 100

        # Historical APR points
        apy_7d = self._apr_to_apy(points.get("weekAgo", 0.0)) * 100 if points.get("weekAgo") else None
        apy_30d = self._apr_to_apy(points.get("monthAgo", 0.0)) * 100 if points.get("monthAgo") else None

        # Composite breakdown
        composite = forward.get("composite") or {}
        apy_base = (composite.get("poolAPY") or 0.0) * 100
        apy_reward_raw = (composite.get("boostedAPR") or 0.0) + (composite.get("rewardsAPR") or 0.0)
        apy_reward = apy_reward_raw * 100 if apy_reward_raw > 0 else None

        # Use forward APY if higher confidence, else historical
        best_apy = max(apy_total, forward_apy) if forward_apy > 0 else apy_total

        # Risk info
        risk_info = raw.get("info") or {}

        # Stablecoin detection
        stable_symbols = {"USDC", "USDT", "DAI", "FRAX", "LUSD", "TUSD", "GUSD", "sUSD", "crvUSD", "GHO", "PYUSD", "USDe"}
        is_stable = symbol.upper() in stable_symbols or any(s in symbol.upper() for s in stable_symbols)

        # Fees
        fees_info = apr_info.get("fees") or {}

        return VaultSnapshot(
            vault_id=f"yearn:{raw.get('chainID', 1)}:{address}",
            source=self.source_name,
            chain=chain_name,
            protocol="yearn-v3" if raw.get("version", "").startswith("3") else "yearn-v2",
            address=address,
            name=raw.get("name", f"Yearn {symbol}"),
            symbol=symbol,
            underlying_tokens=token_info.get("underlyingTokensAddresses") or [],
            # Yield
            apy_total=best_apy,
            apy_base=apy_base,
            apy_reward=apy_reward,
            apy_7d=apy_7d,
            apy_30d=apy_30d,
            # Risk
            tvl_usd=tvl,
            is_stablecoin=is_stable,
            erc4626_compliant=raw.get("version", "").startswith("3"),
            # Meta
            deposit_token=symbol,
            receipt_token=raw.get("symbol", ""),
            fees={
                "performance": fees_info.get("performance", 0.1),
                "management": fees_info.get("management", 0.0),
            },
            updated_at=datetime.utcnow(),
        )

    @staticmethod
    def _apr_to_apy(apr: float, compounds_per_year: int = 52) -> float:
        """Convert APR to APY assuming weekly compounding."""
        if apr <= 0:
            return 0.0
        return (1 + apr / compounds_per_year) ** compounds_per_year - 1

    def _passes_filters(self, vault: VaultSnapshot) -> bool:
        if vault.tvl_usd < settings.min_tvl_global:
            return False
        if vault.apy_total < settings.min_apy_global:
            return False
        if vault.apy_total > 10_000:  # Data error
            return False
        return True
