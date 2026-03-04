"""Tests for signal fusion."""

from datetime import datetime, timedelta

import pytest

from yield_pilot.models import PredictionSignal
from yield_pilot.prediction.signal_fusion import SignalFusion, FusedPrediction


def _make_signal(
    vault_id="v1",
    source="quantitative",
    direction="bullish",
    confidence=0.7,
    magnitude="medium",
    **kwargs,
) -> PredictionSignal:
    return PredictionSignal(
        source=source,
        vault_id=vault_id,
        direction=direction,
        confidence=confidence,
        magnitude=magnitude,
        timeline="days",
        reasoning="Test signal",
        expires_at=datetime.utcnow() + timedelta(hours=24),
        **kwargs,
    )


@pytest.fixture
def fusion():
    return SignalFusion()


class TestSignalFusion:
    def test_empty_signals(self, fusion):
        result = fusion.fuse([])
        assert result == []

    def test_single_bullish_signal(self, fusion):
        signals = [_make_signal(direction="bullish", confidence=0.8)]
        fused = fusion.fuse(signals)
        assert len(fused) == 1
        assert fused[0].direction == "bullish"
        assert fused[0].score > 0

    def test_single_bearish_signal(self, fusion):
        signals = [_make_signal(direction="bearish", confidence=0.8)]
        fused = fusion.fuse(signals)
        assert len(fused) == 1
        assert fused[0].direction == "bearish"
        assert fused[0].score < 0

    def test_neutral_signal(self, fusion):
        signals = [_make_signal(direction="neutral", confidence=0.8)]
        fused = fusion.fuse(signals)
        assert len(fused) == 1
        assert abs(fused[0].score) < 0.5

    def test_multiple_agreeing_signals(self, fusion):
        """Multiple bullish signals → stronger consensus."""
        signals = [
            _make_signal(source="quantitative", direction="bullish", confidence=0.7),
            _make_signal(source="governance", direction="bullish", confidence=0.6),
            _make_signal(source="incentive", direction="bullish", confidence=0.8),
        ]
        fused = fusion.fuse(signals)
        assert len(fused) == 1
        assert fused[0].direction == "bullish"
        assert fused[0].confidence > 0.6

    def test_conflicting_signals(self, fusion):
        """Conflicting signals → lower confidence."""
        signals = [
            _make_signal(source="quantitative", direction="bullish", confidence=0.8),
            _make_signal(source="governance", direction="bearish", confidence=0.8),
        ]
        fused = fusion.fuse(signals)
        assert len(fused) == 1
        # Conflicting signals should have lower confidence than agreeing
        agreeing_signals = [
            _make_signal(source="quantitative", direction="bullish", confidence=0.8),
            _make_signal(source="governance", direction="bullish", confidence=0.8),
        ]
        fused_agreeing = fusion.fuse(agreeing_signals)
        assert fused[0].confidence <= fused_agreeing[0].confidence

    def test_groups_by_vault_id(self, fusion):
        """Signals from different vaults produce separate fused results."""
        signals = [
            _make_signal(vault_id="v1", direction="bullish"),
            _make_signal(vault_id="v2", direction="bearish"),
        ]
        fused = fusion.fuse(signals)
        assert len(fused) == 2
        v1 = next(f for f in fused if f.vault_id == "v1")
        v2 = next(f for f in fused if f.vault_id == "v2")
        assert v1.direction == "bullish"
        assert v2.direction == "bearish"

    def test_expired_signals_excluded(self, fusion):
        """Expired signals should not contribute."""
        signals = [
            _make_signal(direction="bullish", confidence=0.8),
            PredictionSignal(
                source="quantitative",
                vault_id="v1",
                direction="bearish",
                confidence=0.9,
                magnitude="high",
                timeline="days",
                reasoning="Expired",
                expires_at=datetime.utcnow() - timedelta(hours=1),  # Expired
            ),
        ]
        fused = fusion.fuse(signals)
        assert len(fused) == 1
        # The expired bearish should not drag down the score
        assert fused[0].direction == "bullish"

    def test_score_bounded(self, fusion):
        """Fused score should be in [-1, 1]."""
        for direction in ["bullish", "bearish", "neutral"]:
            signals = [
                _make_signal(source=f"s{i}", direction=direction, confidence=0.9)
                for i in range(5)
            ]
            fused = fusion.fuse(signals)
            for f in fused:
                assert -1.0 <= f.score <= 1.0


def _future():
    return datetime.utcnow() + timedelta(hours=24)


class TestFusedPrediction:
    def test_is_actionable(self):
        fp = FusedPrediction(
            vault_id="v1", score=0.5, direction="bullish",
            confidence=0.7, num_signals=3, sources=["q", "g", "i"],
            top_reasoning="test", expires_at=_future(),
        )
        assert fp.is_actionable is True

    def test_not_actionable_low_score(self):
        fp = FusedPrediction(
            vault_id="v1", score=0.1, direction="neutral",
            confidence=0.7, num_signals=1, sources=["q"],
            top_reasoning="test", expires_at=_future(),
        )
        assert fp.is_actionable is False

    def test_not_actionable_low_confidence(self):
        fp = FusedPrediction(
            vault_id="v1", score=0.5, direction="bullish",
            confidence=0.3, num_signals=1, sources=["q"],
            top_reasoning="test", expires_at=_future(),
        )
        assert fp.is_actionable is False

    def test_to_dict(self):
        fp = FusedPrediction(
            vault_id="v1", score=0.5, direction="bullish",
            confidence=0.7, num_signals=3, sources=["q", "g", "i"],
            top_reasoning="test", expires_at=_future(),
        )
        d = fp.to_dict()
        assert d["vault_id"] == "v1"
        assert d["direction"] == "bullish"
        assert d["score"] == 0.5


class TestPredictionScoreConversion:
    def test_bullish_maps_to_high(self, fusion):
        fp = FusedPrediction(
            vault_id="v1", score=0.8, direction="bullish",
            confidence=0.9, num_signals=3, sources=["q"],
            top_reasoning="test", expires_at=_future(),
        )
        score = fusion.to_prediction_score(fp)
        assert score > 75

    def test_bearish_maps_to_low(self, fusion):
        fp = FusedPrediction(
            vault_id="v1", score=-0.8, direction="bearish",
            confidence=0.9, num_signals=3, sources=["q"],
            top_reasoning="test", expires_at=_future(),
        )
        score = fusion.to_prediction_score(fp)
        assert score < 25

    def test_neutral_maps_to_middle(self, fusion):
        fp = FusedPrediction(
            vault_id="v1", score=0.0, direction="neutral",
            confidence=0.5, num_signals=1, sources=["q"],
            top_reasoning="test", expires_at=_future(),
        )
        score = fusion.to_prediction_score(fp)
        assert 40 <= score <= 60
