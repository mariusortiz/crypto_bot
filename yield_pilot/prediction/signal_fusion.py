"""Signal Fusion Engine — aggregates predictions from all sources into weighted consensus."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta

import structlog

from yield_pilot.models import PredictionSignal

logger = structlog.get_logger()

# Weight per signal source (from SPECS)
SOURCE_WEIGHTS = {
    "quantitative": 0.40,
    "incentive": 0.25,
    "governance": 0.20,
    "tvl_flow": 0.15,
}


class SignalFusion:
    """Aggregates multiple prediction signals into a consensus per vault.

    Formula: final_score = Σ(signal.confidence × source_weight × direction_multiplier)

    The fused score is normalized to [-1, 1] range:
    - +1.0 = maximum bullish consensus
    - 0.0 = neutral / conflicting
    - -1.0 = maximum bearish consensus
    """

    def __init__(self, min_confidence: float = 0.3):
        self.min_confidence = min_confidence

    def fuse(self, signals: list[PredictionSignal]) -> list[FusedPrediction]:
        """Aggregate signals by vault_id into fused predictions."""
        # Filter expired and low-confidence signals
        active = [
            s for s in signals
            if not s.is_expired and s.confidence >= self.min_confidence
        ]

        # Group by vault_id
        by_vault: dict[str, list[PredictionSignal]] = defaultdict(list)
        for signal in active:
            by_vault[signal.vault_id].append(signal)

        fused: list[FusedPrediction] = []
        for vault_id, vault_signals in by_vault.items():
            prediction = self._fuse_signals(vault_id, vault_signals)
            fused.append(prediction)

        # Sort by absolute score (strongest signals first)
        fused.sort(key=lambda f: abs(f.score), reverse=True)

        logger.info(
            "fusion.complete",
            input_signals=len(active),
            unique_vaults=len(fused),
            bullish=sum(1 for f in fused if f.direction == "bullish"),
            bearish=sum(1 for f in fused if f.direction == "bearish"),
            neutral=sum(1 for f in fused if f.direction == "neutral"),
        )

        return fused

    def fuse_for_vault(
        self, vault_id: str, signals: list[PredictionSignal]
    ) -> FusedPrediction | None:
        """Fuse signals for a specific vault only."""
        vault_signals = [
            s for s in signals
            if s.vault_id == vault_id
            and not s.is_expired
            and s.confidence >= self.min_confidence
        ]

        # Also include market-wide signals
        market_signals = [
            s for s in signals
            if s.vault_id == "__market__"
            and not s.is_expired
            and s.confidence >= self.min_confidence
        ]

        # Include protocol-wide signals
        # Protocol signals have vault_id like "__protocol:aave__"
        all_relevant = vault_signals + market_signals
        for s in signals:
            if s.vault_id.startswith("__protocol:") and not s.is_expired:
                all_relevant.append(s)

        if not all_relevant:
            return None

        return self._fuse_signals(vault_id, all_relevant)

    def _fuse_signals(
        self, vault_id: str, signals: list[PredictionSignal]
    ) -> FusedPrediction:
        """Compute weighted consensus from a set of signals."""
        if not signals:
            return FusedPrediction(
                vault_id=vault_id,
                score=0.0,
                direction="neutral",
                confidence=0.0,
                num_signals=0,
                sources=[],
                top_reasoning="No signals available",
                expires_at=datetime.utcnow() + timedelta(hours=1),
            )

        weighted_sum = 0.0
        total_weight = 0.0
        max_confidence = 0.0
        sources_seen = set()
        all_reasonings = []

        for signal in signals:
            source_weight = SOURCE_WEIGHTS.get(signal.source, 0.1)
            contribution = signal.confidence * source_weight * signal.direction_multiplier

            # Magnitude amplifier
            magnitude_mult = {"high": 1.3, "medium": 1.0, "low": 0.7}.get(signal.magnitude, 1.0)
            contribution *= magnitude_mult

            weighted_sum += contribution
            total_weight += source_weight * signal.confidence
            max_confidence = max(max_confidence, signal.confidence)
            sources_seen.add(signal.source)
            all_reasonings.append((signal.confidence, signal.reasoning))

        # Normalize to [-1, 1]
        if total_weight > 0:
            score = weighted_sum / total_weight
        else:
            score = 0.0

        # Clamp
        score = max(-1.0, min(1.0, score))

        # Direction from score
        if score > 0.15:
            direction = "bullish"
        elif score < -0.15:
            direction = "bearish"
        else:
            direction = "neutral"

        # Confidence: agreement bonus
        # If all signals agree → higher confidence
        # If signals conflict → lower confidence
        directions = [s.direction for s in signals]
        agreement = max(
            directions.count("bullish"),
            directions.count("bearish"),
            directions.count("neutral"),
        ) / len(directions)

        confidence = min(0.95, max_confidence * agreement)

        # Multi-source bonus: more diverse sources → more reliable
        source_bonus = min(0.15, len(sources_seen) * 0.05)
        confidence = min(0.95, confidence + source_bonus)

        # Pick most confident reasoning
        all_reasonings.sort(key=lambda x: x[0], reverse=True)
        top_reasoning = all_reasonings[0][1] if all_reasonings else ""

        # Earliest expiry among all signals
        expires = min(s.expires_at for s in signals)

        return FusedPrediction(
            vault_id=vault_id,
            score=round(score, 4),
            direction=direction,
            confidence=round(confidence, 3),
            num_signals=len(signals),
            sources=sorted(sources_seen),
            top_reasoning=top_reasoning,
            expires_at=expires,
        )

    def to_prediction_score(self, fused: FusedPrediction) -> float:
        """Convert a fused prediction to a 0-100 score for the scoring engine.

        Maps: -1.0 → 0, 0.0 → 50, +1.0 → 100
        Weighted by confidence.
        """
        # Base score from direction
        base = (fused.score + 1.0) / 2.0 * 100  # Map [-1,1] → [0,100]

        # Blend with neutral (50) based on confidence
        # Low confidence → closer to 50 (neutral)
        # High confidence → closer to the actual score
        return 50 + (base - 50) * fused.confidence


class FusedPrediction:
    """Result of fusing multiple signals for a single vault."""

    def __init__(
        self,
        vault_id: str,
        score: float,
        direction: str,
        confidence: float,
        num_signals: int,
        sources: list[str],
        top_reasoning: str,
        expires_at: datetime,
    ):
        self.vault_id = vault_id
        self.score = score  # [-1, 1]
        self.direction = direction
        self.confidence = confidence
        self.num_signals = num_signals
        self.sources = sources
        self.top_reasoning = top_reasoning
        self.expires_at = expires_at
        self.computed_at = datetime.utcnow()

    def to_dict(self) -> dict:
        return {
            "vault_id": self.vault_id,
            "score": self.score,
            "direction": self.direction,
            "confidence": self.confidence,
            "num_signals": self.num_signals,
            "sources": self.sources,
            "top_reasoning": self.top_reasoning,
            "expires_at": self.expires_at.isoformat(),
            "computed_at": self.computed_at.isoformat(),
        }

    @property
    def is_expired(self) -> bool:
        return datetime.utcnow() > self.expires_at

    @property
    def is_actionable(self) -> bool:
        """Whether this prediction is strong enough to act on."""
        return abs(self.score) > 0.3 and self.confidence > 0.5
