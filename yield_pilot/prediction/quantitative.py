"""Quantitative Prediction Models — Ornstein-Uhlenbeck mean-reversion + regime detection."""

from __future__ import annotations

import math
from datetime import datetime, timedelta

import numpy as np
import structlog

from yield_pilot.models import PredictionSignal, VaultSnapshot

logger = structlog.get_logger()

# Default mean-reversion speed when we can't calibrate
DEFAULT_THETA = 0.1  # ~10 day half-life


class MeanReversionModel:
    """Ornstein-Uhlenbeck based APY prediction.

    dY = θ(μ - Y)dt + σdW

    Uses DefiLlama's mu/sigma plus calibrated θ to predict
    where APY is heading and generate entry/exit signals.
    """

    def predict(self, vault: VaultSnapshot) -> PredictionSignal | None:
        """Generate a mean-reversion signal for a vault."""
        mu = vault.mu
        sigma = vault.sigma
        current_apy = vault.apy_total

        if mu is None or mu <= 0 or sigma is None or sigma <= 0:
            return None

        # Calibrate θ from sigma and mu
        # For a stationary OU process: Var(Y) = σ² / (2θ)
        # DefiLlama sigma is the observed std dev of APY
        # So: θ ≈ σ² / (2 * sigma²_observed) but since they give us sigma directly,
        # we use the ratio of current deviation to sigma as our signal strength
        theta = self._calibrate_theta(vault)

        # Expected APY in 7 days using OU expectation:
        # E[Y(t+Δt)] = μ + (Y(t) - μ) * exp(-θΔt)
        dt = 7.0  # days
        expected_apy_7d = mu + (current_apy - mu) * math.exp(-theta * dt)

        # Deviation from mean in sigma units (z-score)
        z_score = (current_apy - mu) / max(sigma, 0.01)

        # Expected change as % of current APY
        expected_change_pct = (expected_apy_7d - current_apy) / max(current_apy, 0.01) * 100

        # Generate signal
        if z_score > 1.5:
            # Way above mean → expect reversion down
            direction = "bearish"
            confidence = min(0.9, 0.5 + abs(z_score) * 0.15)
            magnitude = "high" if z_score > 2.5 else "medium"
            reasoning = (
                f"APY {current_apy:.1f}% is {z_score:.1f}σ above mean ({mu:.1f}%). "
                f"Expected to revert to ~{expected_apy_7d:.1f}% in 7d "
                f"(θ={theta:.3f}, change: {expected_change_pct:+.1f}%)"
            )
        elif z_score < -1.0:
            # Below mean → expect recovery
            direction = "bullish"
            confidence = min(0.85, 0.4 + abs(z_score) * 0.15)
            magnitude = "medium" if z_score < -2.0 else "low"
            reasoning = (
                f"APY {current_apy:.1f}% is {abs(z_score):.1f}σ below mean ({mu:.1f}%). "
                f"Expected to recover to ~{expected_apy_7d:.1f}% in 7d"
            )
        elif abs(z_score) < 0.3:
            # Near mean → stable
            direction = "neutral"
            confidence = 0.6
            magnitude = "low"
            reasoning = (
                f"APY {current_apy:.1f}% near mean ({mu:.1f}%), "
                f"σ-score: {z_score:+.2f} → stable"
            )
        else:
            # Mild deviation — weak signal
            direction = "bearish" if z_score > 0 else "bullish"
            confidence = 0.3 + abs(z_score) * 0.1
            magnitude = "low"
            reasoning = (
                f"APY {current_apy:.1f}% slightly {'above' if z_score > 0 else 'below'} "
                f"mean ({mu:.1f}%), mild reversion expected"
            )

        return PredictionSignal(
            source="quantitative",
            vault_id=vault.vault_id,
            direction=direction,
            confidence=round(confidence, 3),
            magnitude=magnitude,
            timeline="days",
            reasoning=reasoning,
            expires_at=datetime.utcnow() + timedelta(hours=24),
        )

    def _calibrate_theta(self, vault: VaultSnapshot) -> float:
        """Calibrate mean-reversion speed from available data.

        Uses trend data as proxy for autocorrelation.
        Fast-moving APYs (large trends) → higher θ.
        Slow-moving APYs → lower θ.
        """
        # If we have 7d and 30d trends, compare their ratio
        if vault.apy_trend_7d is not None and vault.apy_trend_30d is not None:
            trend_7d = abs(vault.apy_trend_7d)
            trend_30d = abs(vault.apy_trend_30d)

            if trend_30d > 0 and trend_7d > 0:
                # If 7d trend is much larger than 30d, APY is mean-reverting fast
                ratio = trend_7d / max(trend_30d, 0.01)
                if ratio > 2:
                    return min(0.5, DEFAULT_THETA * 2)  # Fast reversion
                elif ratio < 0.5:
                    return max(0.02, DEFAULT_THETA * 0.5)  # Slow reversion

        # Fallback: use sigma/mu ratio (higher CV → more volatile → faster reversion)
        if vault.mu and vault.sigma and vault.mu > 0:
            cv = vault.sigma / vault.mu
            return max(0.02, min(0.5, cv * 0.3))

        return DEFAULT_THETA


class TVLAPYModel:
    """Models the inverse TVL-APY relationship.

    For reward-incentivized vaults: APY_reward ∝ IncentivePool / TVL
    So if TVL doubles, reward APY roughly halves.
    Base APY stays constant (it's from trading fees, interest, etc.)
    """

    def predict(self, vault: VaultSnapshot) -> PredictionSignal | None:
        """Generate a TVL flow prediction signal."""
        if vault.tvl_trend_7d is None:
            return None

        tvl_trend = vault.tvl_trend_7d  # % change over 7 days
        has_rewards = vault.apy_reward and vault.apy_reward > 0

        # Estimate APY impact from TVL change
        if has_rewards and vault.apy_total > 0:
            reward_fraction = vault.apy_reward / vault.apy_total

            # If TVL grew X%, reward APY will dilute proportionally
            # New reward APY ≈ current_reward_apy / (1 + tvl_growth)
            if tvl_trend > 10:
                dilution_factor = 1 / (1 + tvl_trend / 100)
                new_reward = vault.apy_reward * dilution_factor
                projected_apy = vault.apy_base + new_reward
                apy_change = projected_apy - vault.apy_total
                apy_change_pct = apy_change / max(vault.apy_total, 0.01) * 100

                if apy_change_pct < -15:
                    return PredictionSignal(
                        source="quantitative",
                        vault_id=vault.vault_id,
                        direction="bearish",
                        confidence=min(0.85, 0.5 + abs(apy_change_pct) / 100),
                        magnitude="high" if apy_change_pct < -30 else "medium",
                        timeline="days",
                        reasoning=(
                            f"TVL surging +{tvl_trend:.0f}% (7d). "
                            f"Reward APY ({reward_fraction*100:.0f}% of total) will dilute. "
                            f"Projected APY: {projected_apy:.1f}% (from {vault.apy_total:.1f}%)"
                        ),
                        expires_at=datetime.utcnow() + timedelta(hours=12),
                    )
            elif tvl_trend < -15:
                # TVL dropping → concentration → higher reward per remaining depositor
                concentration_factor = 1 / (1 + tvl_trend / 100)
                new_reward = vault.apy_reward * concentration_factor
                projected_apy = vault.apy_base + new_reward

                # But also a risk signal — why is TVL leaving?
                confidence = 0.4  # Lower confidence because exodus = risk
                return PredictionSignal(
                    source="quantitative",
                    vault_id=vault.vault_id,
                    direction="neutral",  # Mixed: higher APY but risky
                    confidence=confidence,
                    magnitude="medium",
                    timeline="days",
                    reasoning=(
                        f"TVL dropping {tvl_trend:.0f}% (7d). "
                        f"Remaining depositors get higher rewards, but exodus signals risk. "
                        f"Projected APY if stable: {projected_apy:.1f}%"
                    ),
                    expires_at=datetime.utcnow() + timedelta(hours=12),
                )

        # Non-reward vaults: TVL surge = crowding, TVL drop = opportunity
        if tvl_trend > 30:
            return PredictionSignal(
                source="quantitative",
                vault_id=vault.vault_id,
                direction="bearish",
                confidence=0.5,
                magnitude="low",
                timeline="days",
                reasoning=f"TVL surging +{tvl_trend:.0f}% — crowding may reduce yields",
                expires_at=datetime.utcnow() + timedelta(hours=12),
            )
        elif tvl_trend < -25:
            return PredictionSignal(
                source="quantitative",
                vault_id=vault.vault_id,
                direction="bearish",
                confidence=0.55,
                magnitude="medium",
                timeline="days",
                reasoning=f"TVL exodus {tvl_trend:.0f}% — potential underlying issue",
                expires_at=datetime.utcnow() + timedelta(hours=12),
            )

        return None


class RegimeDetector:
    """Detects market-wide yield regimes for strategic adjustment.

    Regimes:
    - HIGH_YIELD: Market is generous → diversify widely
    - LOW_YIELD: Yields compressed → concentrate on best opportunities
    - VOLATILE: High sigma → favor stablecoins, reduce positions
    - INCENTIVE_BOOM: Many vaults with rewards > base → chase incentives
    """

    def detect(self, vaults: list[VaultSnapshot]) -> MarketRegime:
        """Classify current market regime from vault universe."""
        if not vaults or len(vaults) < 10:
            return MarketRegime(
                regime="unknown",
                confidence=0.0,
                stats={},
                recommendation="Insufficient data for regime detection",
            )

        apys = np.array([v.apy_total for v in vaults])
        sigmas = np.array([v.sigma for v in vaults if v.sigma and v.sigma > 0])

        median_apy = float(np.median(apys))
        p25 = float(np.percentile(apys, 25))
        p75 = float(np.percentile(apys, 75))
        mean_sigma = float(np.mean(sigmas)) if len(sigmas) > 0 else 0

        # Count incentive-heavy vaults
        incentive_count = sum(
            1 for v in vaults
            if v.apy_reward and v.apy_base and v.apy_reward > v.apy_base
        )
        incentive_ratio = incentive_count / len(vaults)

        # Regime classification
        regime_scores = {
            "high_yield": 0.0,
            "low_yield": 0.0,
            "volatile": 0.0,
            "incentive_boom": 0.0,
        }

        # High yield: DeFi median typically ranges 2-10%
        if median_apy > 5:
            regime_scores["high_yield"] = min(1.0, median_apy / 10)
        elif median_apy > 3:
            regime_scores["high_yield"] = 0.3
        if p75 > 15:
            regime_scores["high_yield"] += 0.3

        # Low yield: compressed
        if median_apy < 2:
            regime_scores["low_yield"] = min(1.0, 2 / max(median_apy, 0.1))
        elif median_apy < 3:
            regime_scores["low_yield"] = 0.4
        if p75 < 5:
            regime_scores["low_yield"] += 0.3

        # Volatile: high average sigma
        if mean_sigma > 5:
            regime_scores["volatile"] = min(1.0, mean_sigma / 10)

        # Incentive boom: many vaults where rewards dominate
        if incentive_ratio > 0.3:
            regime_scores["incentive_boom"] = min(1.0, incentive_ratio / 0.5)

        # Pick dominant regime
        dominant = max(regime_scores, key=regime_scores.get)
        confidence = regime_scores[dominant]

        recommendations = {
            "high_yield": "Market is generous — diversify across more vaults to capture broad yields",
            "low_yield": "Yields compressed — concentrate on top opportunities, reduce positions",
            "volatile": "High volatility regime — favor stablecoins, reduce degen exposure",
            "incentive_boom": "Incentive wave detected — rotate into rewarded vaults, plan exits before programs end",
        }

        stats = {
            "median_apy": round(median_apy, 2),
            "p25_apy": round(p25, 2),
            "p75_apy": round(p75, 2),
            "mean_sigma": round(mean_sigma, 2),
            "incentive_ratio": round(incentive_ratio, 3),
            "total_vaults": len(vaults),
            "regime_scores": {k: round(v, 3) for k, v in regime_scores.items()},
        }

        logger.info(
            "regime.detected",
            regime=dominant,
            confidence=round(confidence, 2),
            median_apy=round(median_apy, 2),
            incentive_ratio=round(incentive_ratio, 3),
        )

        return MarketRegime(
            regime=dominant,
            confidence=round(confidence, 3),
            stats=stats,
            recommendation=recommendations.get(dominant, ""),
        )


class MarketRegime:
    """Represents the current market-wide yield regime."""

    def __init__(
        self,
        regime: str,
        confidence: float,
        stats: dict,
        recommendation: str,
    ):
        self.regime = regime
        self.confidence = confidence
        self.stats = stats
        self.recommendation = recommendation
        self.detected_at = datetime.utcnow()

    def to_dict(self) -> dict:
        return {
            "regime": self.regime,
            "confidence": self.confidence,
            "stats": self.stats,
            "recommendation": self.recommendation,
            "detected_at": self.detected_at.isoformat(),
        }

    def to_signal(self) -> PredictionSignal:
        """Convert regime to a market-wide prediction signal."""
        direction_map = {
            "high_yield": "bullish",
            "low_yield": "bearish",
            "volatile": "bearish",
            "incentive_boom": "bullish",
        }
        return PredictionSignal(
            source="quantitative",
            vault_id="__market__",
            direction=direction_map.get(self.regime, "neutral"),
            confidence=self.confidence,
            magnitude="high" if self.confidence > 0.7 else "medium",
            timeline="weeks",
            reasoning=self.recommendation,
            expires_at=datetime.utcnow() + timedelta(hours=6),
        )


class QuantitativeEngine:
    """Orchestrates all quantitative prediction models."""

    def __init__(self):
        self.mean_reversion = MeanReversionModel()
        self.tvl_apy = TVLAPYModel()
        self.regime_detector = RegimeDetector()
        self._current_regime: MarketRegime | None = None

    def predict_all(self, vaults: list[VaultSnapshot]) -> list[PredictionSignal]:
        """Run all quantitative models on the vault universe."""
        signals: list[PredictionSignal] = []

        # Detect market regime
        self._current_regime = self.regime_detector.detect(vaults)
        signals.append(self._current_regime.to_signal())

        # Per-vault predictions
        for vault in vaults:
            # Mean reversion
            mr_signal = self.mean_reversion.predict(vault)
            if mr_signal and mr_signal.confidence >= 0.3:
                signals.append(mr_signal)

            # TVL-APY model
            tvl_signal = self.tvl_apy.predict(vault)
            if tvl_signal:
                signals.append(tvl_signal)

        logger.info(
            "quantitative.predict_complete",
            total_signals=len(signals),
            regime=self._current_regime.regime,
            vaults_analyzed=len(vaults),
        )

        return signals

    @property
    def current_regime(self) -> MarketRegime | None:
        return self._current_regime
