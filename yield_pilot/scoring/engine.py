"""Scoring Engine — rates every vault across 6 dimensions."""

from __future__ import annotations

import math
from datetime import datetime

import numpy as np
import structlog

from yield_pilot.config import (
    PROFILE_WEIGHTS,
    RiskProfile,
)
from yield_pilot.models import VaultScore, VaultSnapshot

logger = structlog.get_logger()

# Known audited / battle-tested protocols
TRUSTED_PROTOCOLS = {
    "aave-v3", "aave-v2", "compound-v3", "compound-v2",
    "morpho", "morpho-blue", "maker", "spark",
    "lido", "rocket-pool", "frax-ether",
    "yearn-v3", "yearn-v2", "convex-finance",
    "curve-dex", "uniswap-v3",
    "beefy", "pendle", "euler-v2",
    "sky", "ethena", "usual",
}


class ScoringEngine:
    """Computes composite scores for vaults based on risk profile."""

    def score_vaults(
        self,
        vaults: list[VaultSnapshot],
        profile: RiskProfile,
        deposit_amount_usd: float = 10_000,
        prediction_signals: dict | None = None,
    ) -> list[VaultScore]:
        """Score all vaults and return sorted by composite score (descending).

        Args:
            prediction_signals: Optional dict of vault_id → FusedPrediction
                from the prediction engine. Enhances the prediction score dimension.
        """
        if not vaults:
            return []

        # Pre-compute percentile distributions for normalization
        apys = np.array([v.apy_total for v in vaults])
        tvls = np.array([v.tvl_usd for v in vaults])
        sigmas = np.array([v.sigma or 0.0 for v in vaults])

        ctx = _ScoringContext(
            apy_percentiles=apys,
            tvl_percentiles=tvls,
            sigma_percentiles=sigmas,
            deposit_usd=deposit_amount_usd,
            prediction_signals=prediction_signals or {},
        )

        scores = []
        for vault in vaults:
            try:
                score = self._score_single(vault, profile, ctx)
                scores.append(score)
            except Exception as e:
                logger.debug("scoring.error", vault_id=vault.vault_id, error=str(e))

        scores.sort(key=lambda s: s.composite_score, reverse=True)

        logger.info(
            "scoring.complete",
            profile=profile.value,
            vaults_scored=len(scores),
            top_score=scores[0].composite_score if scores else 0,
        )
        return scores

    def _score_single(
        self,
        vault: VaultSnapshot,
        profile: RiskProfile,
        ctx: _ScoringContext,
    ) -> VaultScore:
        """Compute all 6 dimension scores for a single vault."""
        yield_s = self._yield_score(vault, ctx)
        stability_s = self._stability_score(vault)
        risk_s = self._risk_score(vault)
        momentum_s = self._momentum_score(vault)
        liquidity_s = self._liquidity_score(vault, ctx)
        prediction_s = self._prediction_score(vault, ctx)

        # Weighted composite
        weights = PROFILE_WEIGHTS[profile]
        composite = (
            yield_s * weights.yield_w
            + stability_s * weights.stability
            + risk_s * weights.risk
            + momentum_s * weights.momentum
            + liquidity_s * weights.liquidity
            + prediction_s * weights.prediction
        )

        # Degen boost: raw APY matters more than risk-adjusted yield
        if profile == RiskProfile.DEGEN:
            raw_yield_bonus = min(30, vault.apy_total / 10)  # +1 per 10% APY, capped at 30
            composite = composite * 0.6 + raw_yield_bonus + yield_s * 0.1

        return VaultScore(
            vault_id=vault.vault_id,
            yield_score=round(yield_s, 2),
            stability_score=round(stability_s, 2),
            risk_score=round(risk_s, 2),
            momentum_score=round(momentum_s, 2),
            liquidity_score=round(liquidity_s, 2),
            prediction_score=round(prediction_s, 2),
            composite_score=round(composite, 2),
            details={
                "profile": profile.value,
                "apy": vault.apy_total,
                "tvl": vault.tvl_usd,
                "chain": vault.chain,
                "protocol": vault.protocol,
            },
            computed_at=datetime.utcnow(),
        )

    def _yield_score(self, vault: VaultSnapshot, ctx: _ScoringContext) -> float:
        """Yield adjusted for volatility (Sharpe-like ratio)."""
        sigma = vault.sigma if vault.sigma and vault.sigma > 0 else 1.0
        yield_adjusted = vault.apy_total / sigma

        # Percentile rank among all vaults
        return _percentile_rank(yield_adjusted, ctx.yield_adjusted_values(vault))

    def _stability_score(self, vault: VaultSnapshot) -> float:
        """How stable/predictable is the yield over time."""
        score = 50.0  # Base

        if vault.mu and vault.sigma:
            # Coefficient of variation (lower = more stable)
            cv = vault.sigma / max(vault.mu, 0.01)
            cv_score = max(0, (1 - min(cv, 2.0) / 2.0)) * 50  # 0-50 range
            score = cv_score

        # Trend consistency bonus
        if vault.apy_trend_7d is not None and vault.apy_trend_30d is not None:
            # Both positive = consistent uptrend
            if vault.apy_trend_7d > 0 and vault.apy_trend_30d > 0:
                score += 20
            # Both negative = consistent downtrend (bad)
            elif vault.apy_trend_7d < 0 and vault.apy_trend_30d < 0:
                score -= 15
            # Mixed = noisy
            else:
                score += 0

        # Stablecoins are inherently more stable
        if vault.is_stablecoin:
            score += 15

        # No impermanent loss = more predictable
        if vault.il_risk == "no":
            score += 10

        return max(0, min(100, score))

    def _risk_score(self, vault: VaultSnapshot) -> float:
        """Higher = safer. Evaluates protocol risk, TVL, audit status."""
        score = 0.0

        # Protocol trust (0-25)
        protocol_key = vault.protocol.lower().replace(" ", "-")
        if protocol_key in TRUSTED_PROTOCOLS or any(t in protocol_key for t in TRUSTED_PROTOCOLS):
            score += 25
        elif vault.tvl_usd > 50_000_000:
            score += 15  # Large TVL = probably legit
        elif vault.tvl_usd > 10_000_000:
            score += 10

        # TVL score (0-25) — logarithmic scale
        if vault.tvl_usd > 0:
            tvl_log = math.log10(vault.tvl_usd)
            # $100k = 5, $1M = 6, $10M = 7, $100M = 8, $1B = 9
            tvl_score = min(25, max(0, (tvl_log - 5) * 8.33))
            score += tvl_score

        # Impermanent loss risk (0-20)
        if vault.il_risk == "no":
            score += 20
        elif vault.exposure == "single":
            score += 15
        else:
            score += 5

        # Stablecoin exposure (0-15)
        if vault.is_stablecoin:
            score += 15
        elif vault.exposure == "single":
            score += 8

        # ERC-4626 compliance (0-15) — standardized = less custom risk
        if vault.erc4626_compliant:
            score += 15
        else:
            score += 5

        return max(0, min(100, score))

    def _momentum_score(self, vault: VaultSnapshot) -> float:
        """Yield trend direction and strength."""
        score = 50.0  # Neutral baseline

        # Short-term momentum (weight 0.3)
        if vault.apy_trend_1d is not None:
            # Clamp to ±50 to avoid outliers
            clamped = max(-50, min(50, vault.apy_trend_1d))
            score += clamped * 0.3

        # Medium-term momentum (weight 0.5) — most important
        if vault.apy_trend_7d is not None:
            clamped = max(-50, min(50, vault.apy_trend_7d))
            score += clamped * 0.5

        # Long-term momentum (weight 0.2)
        if vault.apy_trend_30d is not None:
            clamped = max(-50, min(50, vault.apy_trend_30d))
            score += clamped * 0.2

        return max(0, min(100, score))

    def _liquidity_score(self, vault: VaultSnapshot, ctx: _ScoringContext) -> float:
        """Can we enter and exit without moving the market."""
        if vault.tvl_usd <= 0:
            return 0.0

        # Our deposit as % of TVL (impact ratio)
        impact_ratio = ctx.deposit_usd / vault.tvl_usd

        # Estimated slippage based on impact
        if impact_ratio < 0.001:  # < 0.1% of TVL
            slippage = 0.0
        elif impact_ratio < 0.01:  # < 1% of TVL
            slippage = impact_ratio * 2
        elif impact_ratio < 0.05:  # < 5% of TVL
            slippage = impact_ratio * 5
        else:
            slippage = 0.5  # 50% slippage estimate for huge positions

        # Exit capacity: can we get out safely? (5% of TVL rule)
        exit_capacity_ratio = min(1.0, (vault.tvl_usd * 0.05) / max(ctx.deposit_usd, 1))

        # Lock penalty
        lock_penalty = 0.0
        if vault.has_lock:
            lock_penalty = 0.3  # 30% penalty for locked vaults

        score = 100 * (1 - slippage) * exit_capacity_ratio * (1 - lock_penalty)
        return max(0, min(100, score))

    def _prediction_score(self, vault: VaultSnapshot, ctx: _ScoringContext | None = None) -> float:
        """ML prediction + TVL flow + fused prediction signals."""
        score = 50.0  # Neutral

        # 1. Check for fused prediction signal from the prediction engine (weight 0.5)
        has_fused = False
        if ctx and ctx.prediction_signals:
            fused = ctx.prediction_signals.get(vault.vault_id)
            if fused and not fused.is_expired:
                # Convert fused score [-1, 1] to [0, 100]
                from yield_pilot.prediction.signal_fusion import SignalFusion
                fusion = SignalFusion()
                fused_score = fusion.to_prediction_score(fused)
                score = fused_score * 0.5 + score * 0.5
                has_fused = True

        # 2. DefiLlama's ML predictions (weight: 0.4 if no fused, 0.2 if fused)
        dl_weight = 0.2 if has_fused else 0.4
        if vault.prediction_class and vault.prediction_probability is not None:
            if vault.prediction_class in ("Stable/Up",):
                pred_signal = vault.prediction_probability
            else:
                pred_signal = 100 - vault.prediction_probability
            score = pred_signal * dl_weight + score * (1 - dl_weight)

        # 3. TVL flow signal (weight 0.15 if fused, 0.3 if not)
        if vault.tvl_trend_7d is not None:
            if -10 < vault.tvl_trend_7d < 10:
                score += 10
            elif vault.tvl_trend_7d > 30:
                score -= 15
            elif vault.tvl_trend_7d < -20:
                score -= 20

        # 4. Reward sustainability (weight 0.15 if fused, 0.3 if not)
        if vault.apy_reward is not None and vault.apy_total > 0:
            reward_pct = vault.apy_reward / vault.apy_total
            if reward_pct > 0.8:
                score -= 15
            elif reward_pct > 0.5:
                score -= 5
            elif reward_pct < 0.2:
                score += 10

        return max(0, min(100, score))


class _ScoringContext:
    """Pre-computed distributions for normalization."""

    def __init__(
        self,
        apy_percentiles: np.ndarray,
        tvl_percentiles: np.ndarray,
        sigma_percentiles: np.ndarray,
        deposit_usd: float,
        prediction_signals: dict | None = None,
    ):
        self.apys = apy_percentiles
        self.tvls = tvl_percentiles
        self.sigmas = sigma_percentiles
        self.deposit_usd = deposit_usd
        self.prediction_signals = prediction_signals or {}

    def yield_adjusted_values(self, vault: VaultSnapshot) -> float:
        """Compute percentile rank for yield-adjusted score."""
        sigma = vault.sigma if vault.sigma and vault.sigma > 0 else 1.0
        val = vault.apy_total / sigma
        # Compute against distribution of all vaults
        all_adjusted = self.apys / np.maximum(self.sigmas, 1.0)
        return _percentile_rank(val, all_adjusted)


def _percentile_rank(value: float, distribution: np.ndarray | float) -> float:
    """Compute percentile rank (0-100) of value within distribution."""
    if isinstance(distribution, (int, float)):
        return distribution  # Already computed

    if len(distribution) == 0:
        return 50.0

    rank = np.searchsorted(np.sort(distribution), value) / len(distribution) * 100
    return max(0, min(100, float(rank)))
