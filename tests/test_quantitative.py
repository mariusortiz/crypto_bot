"""Tests for quantitative prediction models."""

from datetime import datetime

import pytest

from yield_pilot.models import VaultSnapshot
from yield_pilot.prediction.quantitative import (
    MeanReversionModel,
    TVLAPYModel,
    RegimeDetector,
    QuantitativeEngine,
)


def _make_vault(**overrides) -> VaultSnapshot:
    defaults = {
        "vault_id": "test-vault",
        "source": "defillama",
        "chain": "Ethereum",
        "protocol": "aave-v3",
        "name": "Test Vault",
        "symbol": "USDC",
        "apy_total": 5.0,
        "apy_base": 4.0,
        "mu": 5.0,
        "sigma": 2.0,
        "tvl_usd": 10_000_000,
    }
    defaults.update(overrides)
    return VaultSnapshot(**defaults)


class TestMeanReversion:
    def setup_method(self):
        self.model = MeanReversionModel()

    def test_above_mean_is_bearish(self):
        """APY far above mean → expect reversion down."""
        vault = _make_vault(apy_total=15.0, mu=5.0, sigma=2.0)
        signal = self.model.predict(vault)
        assert signal is not None
        assert signal.direction == "bearish"
        assert signal.confidence > 0.5

    def test_below_mean_is_bullish(self):
        """APY below mean → expect recovery."""
        vault = _make_vault(apy_total=1.0, mu=5.0, sigma=2.0)
        signal = self.model.predict(vault)
        assert signal is not None
        assert signal.direction == "bullish"

    def test_near_mean_is_neutral(self):
        """APY close to mean → stable."""
        vault = _make_vault(apy_total=5.1, mu=5.0, sigma=2.0)
        signal = self.model.predict(vault)
        assert signal is not None
        assert signal.direction == "neutral"

    def test_no_mu_returns_none(self):
        vault = _make_vault(mu=None, sigma=2.0)
        assert self.model.predict(vault) is None

    def test_no_sigma_returns_none(self):
        vault = _make_vault(mu=5.0, sigma=None)
        assert self.model.predict(vault) is None

    def test_zero_mu_returns_none(self):
        vault = _make_vault(mu=0, sigma=2.0)
        assert self.model.predict(vault) is None

    def test_confidence_bounded(self):
        """Confidence should be in [0, 1]."""
        for z in [0.5, 1.0, 2.0, 5.0, 10.0]:
            vault = _make_vault(apy_total=5.0 + z * 2.0, mu=5.0, sigma=2.0)
            signal = self.model.predict(vault)
            if signal:
                assert 0 <= signal.confidence <= 1.0

    def test_signal_has_expiry(self):
        vault = _make_vault(apy_total=15.0, mu=5.0, sigma=2.0)
        signal = self.model.predict(vault)
        assert signal.expires_at > datetime.utcnow()

    def test_theta_calibration_fast(self):
        """Vault with high 7d vs 30d trend ratio → fast reversion."""
        vault = _make_vault(apy_trend_7d=20.0, apy_trend_30d=5.0)
        theta = self.model._calibrate_theta(vault)
        assert theta > 0.1  # Faster than default

    def test_theta_calibration_slow(self):
        """Vault with low 7d vs 30d trend ratio → slow reversion."""
        vault = _make_vault(apy_trend_7d=2.0, apy_trend_30d=10.0)
        theta = self.model._calibrate_theta(vault)
        assert theta < 0.1  # Slower than default


class TestTVLAPYModel:
    def setup_method(self):
        self.model = TVLAPYModel()

    def test_tvl_surge_dilutes_rewards(self):
        """TVL surging on reward-heavy vault → bearish."""
        vault = _make_vault(
            tvl_trend_7d=25,
            apy_reward=8.0,
            apy_base=2.0,
            apy_total=10.0,
        )
        signal = self.model.predict(vault)
        assert signal is not None
        assert signal.direction == "bearish"

    def test_tvl_drop_with_rewards_is_neutral(self):
        """TVL dropping = higher per-user rewards but risky."""
        vault = _make_vault(
            tvl_trend_7d=-20,
            apy_reward=8.0,
            apy_base=2.0,
            apy_total=10.0,
        )
        signal = self.model.predict(vault)
        assert signal is not None
        assert signal.direction == "neutral"  # Mixed signal

    def test_no_trend_returns_none(self):
        vault = _make_vault(tvl_trend_7d=None)
        assert self.model.predict(vault) is None

    def test_stable_tvl_returns_none(self):
        """Stable TVL = no signal."""
        vault = _make_vault(tvl_trend_7d=2.0, apy_reward=1.0, apy_total=5.0)
        assert self.model.predict(vault) is None

    def test_large_tvl_surge_no_rewards(self):
        """Big TVL surge without rewards → crowding."""
        vault = _make_vault(tvl_trend_7d=40, apy_reward=None)
        signal = self.model.predict(vault)
        assert signal is not None
        assert signal.direction == "bearish"


class TestRegimeDetector:
    def setup_method(self):
        self.detector = RegimeDetector()

    def _make_vaults(self, n=50, **overrides):
        return [
            _make_vault(vault_id=f"v-{i}", **overrides)
            for i in range(n)
        ]

    def test_insufficient_data(self):
        vaults = self._make_vaults(5)
        regime = self.detector.detect(vaults)
        assert regime.regime == "unknown"

    def test_high_yield_regime(self):
        vaults = self._make_vaults(50, apy_total=12.0, sigma=2.0)
        regime = self.detector.detect(vaults)
        assert regime.regime == "high_yield"
        assert regime.confidence > 0

    def test_low_yield_regime(self):
        vaults = self._make_vaults(50, apy_total=1.0, sigma=1.0)
        regime = self.detector.detect(vaults)
        assert regime.regime == "low_yield"

    def test_volatile_regime(self):
        vaults = self._make_vaults(50, apy_total=5.0, sigma=15.0)
        regime = self.detector.detect(vaults)
        assert regime.regime == "volatile"

    def test_incentive_boom(self):
        """Most vaults with rewards > base → incentive boom."""
        # Use low APY (3.0) so high_yield doesn't dominate
        vaults = self._make_vaults(
            50, apy_total=3.0, apy_base=1.0, apy_reward=2.0, sigma=1.0,
        )
        regime = self.detector.detect(vaults)
        assert regime.regime == "incentive_boom"

    def test_regime_has_stats(self):
        vaults = self._make_vaults(50, apy_total=5.0)
        regime = self.detector.detect(vaults)
        assert "median_apy" in regime.stats
        assert "total_vaults" in regime.stats

    def test_regime_to_signal(self):
        vaults = self._make_vaults(50, apy_total=12.0)
        regime = self.detector.detect(vaults)
        signal = regime.to_signal()
        assert signal.vault_id == "__market__"
        assert signal.source == "quantitative"


class TestQuantitativeEngine:
    def test_predict_all(self):
        engine = QuantitativeEngine()
        vaults = [
            _make_vault(vault_id=f"v-{i}", apy_total=5 + i, mu=5.0, sigma=2.0)
            for i in range(20)
        ]
        signals = engine.predict_all(vaults)
        assert len(signals) > 0
        # Should have at least the regime signal
        market_signals = [s for s in signals if s.vault_id == "__market__"]
        assert len(market_signals) == 1

    def test_current_regime_populated(self):
        engine = QuantitativeEngine()
        vaults = [_make_vault(vault_id=f"v-{i}") for i in range(20)]
        engine.predict_all(vaults)
        assert engine.current_regime is not None
