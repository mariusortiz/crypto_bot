"""Tests for the ScoringEngine."""

from datetime import datetime

import pytest

from yield_pilot.config import RiskProfile
from yield_pilot.models import VaultSnapshot
from yield_pilot.scoring.engine import ScoringEngine


def _make_vault(**overrides) -> VaultSnapshot:
    """Create a test VaultSnapshot with sensible defaults."""
    defaults = {
        "vault_id": "test-vault-001",
        "source": "defillama",
        "chain": "Ethereum",
        "protocol": "aave-v3",
        "name": "Aave V3 USDC",
        "symbol": "USDC",
        "apy_total": 5.0,
        "apy_base": 4.0,
        "apy_reward": 1.0,
        "tvl_usd": 50_000_000,
        "mu": 4.5,
        "sigma": 1.5,
        "is_stablecoin": True,
        "il_risk": "no",
        "exposure": "single",
        "erc4626_compliant": True,
    }
    defaults.update(overrides)
    return VaultSnapshot(**defaults)


@pytest.fixture
def engine():
    return ScoringEngine()


@pytest.fixture
def sample_vaults():
    """A diverse set of vaults for scoring."""
    return [
        _make_vault(
            vault_id="v1", protocol="aave-v3", apy_total=5.0,
            tvl_usd=100_000_000, sigma=1.0, is_stablecoin=True,
        ),
        _make_vault(
            vault_id="v2", protocol="curve-dex", apy_total=12.0,
            tvl_usd=30_000_000, sigma=3.0, is_stablecoin=True,
        ),
        _make_vault(
            vault_id="v3", protocol="pendle", apy_total=25.0,
            tvl_usd=5_000_000, sigma=8.0, is_stablecoin=False,
            il_risk="yes", exposure="multi",
        ),
        _make_vault(
            vault_id="v4", protocol="unknown-dex", apy_total=200.0,
            tvl_usd=100_000, sigma=50.0, is_stablecoin=False,
            erc4626_compliant=False, il_risk="yes",
        ),
        _make_vault(
            vault_id="v5", protocol="morpho", apy_total=8.0,
            tvl_usd=80_000_000, sigma=1.5, is_stablecoin=True,
        ),
    ]


class TestScoringBasics:
    def test_score_empty_list(self, engine):
        result = engine.score_vaults([], RiskProfile.BALANCED)
        assert result == []

    def test_score_returns_sorted(self, engine, sample_vaults):
        scores = engine.score_vaults(sample_vaults, RiskProfile.BALANCED)
        assert len(scores) == len(sample_vaults)
        # Should be sorted descending by composite score
        for i in range(len(scores) - 1):
            assert scores[i].composite_score >= scores[i + 1].composite_score

    def test_all_dimensions_present(self, engine, sample_vaults):
        scores = engine.score_vaults(sample_vaults, RiskProfile.BALANCED)
        for s in scores:
            assert 0 <= s.yield_score <= 100
            assert 0 <= s.stability_score <= 100
            assert 0 <= s.risk_score <= 100
            assert 0 <= s.momentum_score <= 100
            assert 0 <= s.liquidity_score <= 100
            assert 0 <= s.prediction_score <= 100


class TestProfileBehavior:
    def test_conservative_prefers_safe(self, engine, sample_vaults):
        scores = engine.score_vaults(sample_vaults, RiskProfile.CONSERVATIVE)
        # Aave (high TVL, stablecoin, trusted) should rank above unknown dex
        aave_score = next(s for s in scores if s.vault_id == "v1")
        unknown_score = next(s for s in scores if s.vault_id == "v4")
        assert aave_score.composite_score > unknown_score.composite_score

    def test_degen_boosts_high_apy(self, engine, sample_vaults):
        scores = engine.score_vaults(sample_vaults, RiskProfile.DEGEN)
        # The 200% APY vault should rank high for degen
        high_apy = next(s for s in scores if s.vault_id == "v4")
        low_apy = next(s for s in scores if s.vault_id == "v1")
        assert high_apy.composite_score > low_apy.composite_score

    def test_different_profiles_different_rankings(self, engine, sample_vaults):
        conservative = engine.score_vaults(sample_vaults, RiskProfile.CONSERVATIVE)
        degen = engine.score_vaults(sample_vaults, RiskProfile.DEGEN)
        # Top vault should differ between conservative and degen
        assert conservative[0].vault_id != degen[0].vault_id


class TestRiskScore:
    def test_trusted_protocol_bonus(self, engine):
        trusted = _make_vault(vault_id="v-trusted", protocol="aave-v3", tvl_usd=50_000_000)
        untrusted = _make_vault(vault_id="v-untrusted", protocol="random-protocol", tvl_usd=50_000_000)
        scores = engine.score_vaults([trusted, untrusted], RiskProfile.BALANCED)
        trusted_s = next(s for s in scores if s.vault_id == "v-trusted")
        untrusted_s = next(s for s in scores if s.vault_id == "v-untrusted")
        assert trusted_s.risk_score > untrusted_s.risk_score

    def test_stablecoin_safer(self, engine):
        stable = _make_vault(is_stablecoin=True, il_risk="no")
        volatile = _make_vault(
            vault_id="v-volatile", is_stablecoin=False,
            il_risk="yes", exposure="multi",
        )
        scores = engine.score_vaults([stable, volatile], RiskProfile.BALANCED)
        stable_s = next(s for s in scores if s.vault_id == stable.vault_id)
        volatile_s = next(s for s in scores if s.vault_id == volatile.vault_id)
        assert stable_s.risk_score > volatile_s.risk_score


class TestLiquidityScore:
    def test_large_tvl_high_liquidity(self, engine):
        big = _make_vault(tvl_usd=1_000_000_000)
        small = _make_vault(vault_id="v-small", tvl_usd=50_000)
        scores = engine.score_vaults([big, small], RiskProfile.BALANCED, deposit_amount_usd=10_000)
        big_s = next(s for s in scores if s.vault_id == big.vault_id)
        small_s = next(s for s in scores if s.vault_id == small.vault_id)
        assert big_s.liquidity_score > small_s.liquidity_score

    def test_locked_vault_penalty(self, engine):
        unlocked = _make_vault(has_lock=False)
        locked = _make_vault(vault_id="v-locked", has_lock=True)
        scores = engine.score_vaults([unlocked, locked], RiskProfile.BALANCED)
        unlocked_s = next(s for s in scores if s.vault_id == unlocked.vault_id)
        locked_s = next(s for s in scores if s.vault_id == locked.vault_id)
        assert unlocked_s.liquidity_score > locked_s.liquidity_score


class TestMomentumScore:
    def test_uptrend_positive_momentum(self, engine):
        up = _make_vault(apy_trend_1d=10, apy_trend_7d=20, apy_trend_30d=15)
        down = _make_vault(
            vault_id="v-down",
            apy_trend_1d=-10, apy_trend_7d=-20, apy_trend_30d=-15,
        )
        scores = engine.score_vaults([up, down], RiskProfile.BALANCED)
        up_s = next(s for s in scores if s.vault_id == up.vault_id)
        down_s = next(s for s in scores if s.vault_id == down.vault_id)
        assert up_s.momentum_score > down_s.momentum_score
