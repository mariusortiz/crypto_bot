"""Degen Scanner — specialized discovery and risk-filtering for high-APY vaults."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import structlog

from yield_pilot.config import settings
from yield_pilot.models import VaultSnapshot

logger = structlog.get_logger()

# Protocols known to be forks of battle-tested code
KNOWN_FORK_BASES = {
    "aave", "compound", "morpho", "uniswap", "curve", "balancer",
    "sushiswap", "pancakeswap", "velodrome", "aerodrome",
    "yearn", "beefy", "convex", "pendle",
}

# Protocols with known track record (even if not Tier 1)
KNOWN_PROTOCOLS = {
    "aerodrome-slipstream", "aerodrome-v2", "velodrome-v3", "velodrome-v2",
    "sushiswap-v3", "joe-v2.2", "uniswap-v4", "uniswap-v3",
    "beefy", "pendle", "convex-finance",
    "hyperliquid", "jupiter", "raydium",
    "balancer-v3", "balancer-v2",
}


@dataclass
class DegenAnalysis:
    """Risk analysis for a degen vault candidate."""

    vault_id: str
    vault_name: str
    chain: str
    protocol: str
    apy: float
    tvl_usd: float

    # Scores (0-100)
    safety_score: int  # How likely is it NOT a rug
    opportunity_score: int  # How good is the yield opportunity
    timing_score: int  # Are we early or late

    # Red flags
    red_flags: list[str]
    green_flags: list[str]

    # Verdict
    verdict: str  # "ENTER", "WATCH", "SKIP"
    max_allocation_usd: float  # Recommended max position size
    suggested_hold_days: int  # How long to hold

    def to_dict(self) -> dict:
        return {
            "vault_id": self.vault_id,
            "vault_name": self.vault_name,
            "chain": self.chain,
            "protocol": self.protocol,
            "apy": round(self.apy, 1),
            "tvl_usd": round(self.tvl_usd, 0),
            "safety_score": self.safety_score,
            "opportunity_score": self.opportunity_score,
            "timing_score": self.timing_score,
            "total_score": self.safety_score + self.opportunity_score + self.timing_score,
            "red_flags": self.red_flags,
            "green_flags": self.green_flags,
            "verdict": self.verdict,
            "max_allocation_usd": round(self.max_allocation_usd, 0),
            "suggested_hold_days": self.suggested_hold_days,
        }


class DegenScanner:
    """Scans and risk-filters high-APY vault opportunities."""

    def scan(
        self,
        vaults: list[VaultSnapshot],
        deposit_usd: float = 1_000,
    ) -> list[DegenAnalysis]:
        """Scan vaults for degen opportunities with risk analysis."""
        degen_cfg = settings.degen

        # Filter to degen-eligible vaults
        candidates = [
            v for v in vaults
            if v.apy_total >= degen_cfg.min_apy
            and v.tvl_usd >= degen_cfg.min_tvl
            and v.tvl_usd <= degen_cfg.max_tvl
        ]

        analyses = []
        for vault in candidates:
            analysis = self._analyze(vault, deposit_usd)
            analyses.append(analysis)

        # Sort by total score descending
        analyses.sort(
            key=lambda a: a.safety_score + a.opportunity_score + a.timing_score,
            reverse=True,
        )

        enters = sum(1 for a in analyses if a.verdict == "ENTER")
        watches = sum(1 for a in analyses if a.verdict == "WATCH")
        skips = sum(1 for a in analyses if a.verdict == "SKIP")

        logger.info(
            "degen.scan_complete",
            candidates=len(candidates),
            enter=enters,
            watch=watches,
            skip=skips,
        )

        return analyses

    def _analyze(self, vault: VaultSnapshot, deposit_usd: float) -> DegenAnalysis:
        """Perform risk analysis on a single vault."""
        red_flags: list[str] = []
        green_flags: list[str] = []

        safety = self._safety_score(vault, red_flags, green_flags)
        opportunity = self._opportunity_score(vault, red_flags, green_flags)
        timing = self._timing_score(vault, red_flags, green_flags)

        total = safety + opportunity + timing

        # Verdict thresholds
        if total >= 180 and safety >= 40:
            verdict = "ENTER"
        elif total >= 120 and safety >= 25:
            verdict = "WATCH"
        else:
            verdict = "SKIP"

        # If critical red flags, force SKIP
        critical_flags = {"APY > 5000% — likely data error", "TVL extremely low", "No prediction data + extremely high APY"}
        if red_flags and any(f in critical_flags for f in red_flags):
            verdict = "SKIP"

        # Max allocation: scale down for riskier vaults
        max_pct = settings.degen.max_per_vault_pct
        if safety < 30:
            max_pct *= 0.5  # Half allocation for sketchy vaults
        max_alloc = deposit_usd * max_pct

        # Suggested hold time
        if vault.apy_total > 500:
            hold_days = 3  # Very high APY = very short hold
        elif vault.apy_total > 200:
            hold_days = 7
        else:
            hold_days = 14

        return DegenAnalysis(
            vault_id=vault.vault_id,
            vault_name=vault.name,
            chain=vault.chain,
            protocol=vault.protocol,
            apy=vault.apy_total,
            tvl_usd=vault.tvl_usd,
            safety_score=safety,
            opportunity_score=opportunity,
            timing_score=timing,
            red_flags=red_flags,
            green_flags=green_flags,
            verdict=verdict,
            max_allocation_usd=max_alloc,
            suggested_hold_days=hold_days,
        )

    def _safety_score(
        self, vault: VaultSnapshot, red_flags: list[str], green_flags: list[str]
    ) -> int:
        """Score how safe the vault is (0-100). Higher = safer."""
        score = 30  # Base

        # Protocol reputation
        proto = vault.protocol.lower()
        if proto in KNOWN_PROTOCOLS:
            score += 25
            green_flags.append(f"Known protocol: {vault.protocol}")
        elif any(base in proto for base in KNOWN_FORK_BASES):
            score += 15
            green_flags.append(f"Fork of known protocol base")
        else:
            score -= 10
            red_flags.append(f"Unknown protocol: {vault.protocol}")

        # TVL assessment
        if vault.tvl_usd > 5_000_000:
            score += 15
            green_flags.append(f"Solid TVL: ${vault.tvl_usd:,.0f}")
        elif vault.tvl_usd > 1_000_000:
            score += 8
        elif vault.tvl_usd < 100_000:
            score -= 15
            red_flags.append("TVL extremely low")

        # APY sanity
        if vault.apy_total > 5000:
            score -= 20
            red_flags.append("APY > 5000% — likely data error")
        elif vault.apy_total > 1000:
            score -= 10
            red_flags.append("APY > 1000% — likely unsustainable")

        # Yield source
        if vault.apy_reward and vault.apy_base and vault.apy_base > 0:
            reward_ratio = vault.apy_reward / vault.apy_total
            if reward_ratio > 0.9:
                score -= 10
                red_flags.append(f"90%+ yield from rewards — fragile")
            elif reward_ratio < 0.5:
                score += 10
                green_flags.append("Yield mostly organic (not just incentives)")

        # Stablecoin = inherently less risky
        if vault.is_stablecoin:
            score += 10
            green_flags.append("Stablecoin vault — no price risk")

        # Single vs multi exposure
        if vault.il_risk == "no":
            score += 5
        else:
            red_flags.append("Impermanent loss risk")

        return max(0, min(100, score))

    def _opportunity_score(
        self, vault: VaultSnapshot, red_flags: list[str], green_flags: list[str]
    ) -> int:
        """Score how attractive the opportunity is (0-100)."""
        score = 20  # Base

        # Raw APY attraction
        if vault.apy_total >= 500:
            score += 35
            green_flags.append(f"Very high APY: {vault.apy_total:.0f}%")
        elif vault.apy_total >= 200:
            score += 25
            green_flags.append(f"High APY: {vault.apy_total:.0f}%")
        elif vault.apy_total >= 100:
            score += 15

        # TVL sweet spot (not too small, not too big)
        if 500_000 <= vault.tvl_usd <= 5_000_000:
            score += 15
            green_flags.append("TVL in sweet spot — not yet crowded")
        elif vault.tvl_usd > 5_000_000:
            score += 5  # Already crowded
        else:
            score += 10  # Small but risky

        # ML prediction (if available)
        if vault.prediction_class == "Stable/Up":
            score += 15
            green_flags.append("ML prediction: Stable/Up")
        elif vault.prediction_class == "Down":
            score -= 10
            red_flags.append("ML prediction: Down")
        elif not vault.prediction_class and vault.apy_total > 500:
            red_flags.append("No prediction data + extremely high APY")

        return max(0, min(100, score))

    def _timing_score(
        self, vault: VaultSnapshot, red_flags: list[str], green_flags: list[str]
    ) -> int:
        """Score whether we're early or late (0-100). Higher = better timing."""
        score = 50  # Neutral

        # APY trend — rising = early, falling = late
        if vault.apy_trend_7d is not None:
            if vault.apy_trend_7d > 20:
                score += 20
                green_flags.append("APY rising strongly (+7d)")
            elif vault.apy_trend_7d > 5:
                score += 10
            elif vault.apy_trend_7d < -20:
                score -= 20
                red_flags.append("APY dropping fast (-7d)")
            elif vault.apy_trend_7d < -5:
                score -= 10

        # TVL trend — rapidly increasing TVL = dilution coming
        if vault.tvl_trend_7d is not None:
            if vault.tvl_trend_7d > 50:
                score -= 15
                red_flags.append("TVL surging — yield dilution imminent")
            elif vault.tvl_trend_7d > 20:
                score -= 5
            elif vault.tvl_trend_7d < -20:
                score -= 10
                red_flags.append("TVL dropping — potential exodus")
            elif -5 < vault.tvl_trend_7d < 5:
                score += 10
                green_flags.append("TVL stable — not yet discovered")

        # Mean reversion signal
        if vault.mu and vault.apy_total > vault.mu * 1.5:
            score -= 10
            red_flags.append(f"APY 50%+ above mean — reversion likely")
        elif vault.mu and vault.apy_total < vault.mu * 0.8:
            score += 10
            green_flags.append("APY below historical mean — potential recovery")

        return max(0, min(100, score))
