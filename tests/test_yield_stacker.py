"""Tests for the Yield Stacking Module."""

import pytest

from yield_pilot.config import RiskProfile
from yield_pilot.execution.yield_stacker import (
    YieldStacker,
    StackPosition,
    StackStatus,
    MIN_HEALTH_FACTOR,
)
from yield_pilot.models import VaultSnapshot


def _make_vault(**overrides) -> VaultSnapshot:
    defaults = {
        "vault_id": "test-vault",
        "source": "defillama",
        "chain": "Ethereum",
        "protocol": "morpho",
        "name": "Morpho USDC",
        "symbol": "USDC",
        "deposit_token": "USDC",
        "receipt_token": "mUSDC",
        "apy_total": 8.0,
        "apy_base": 8.0,
        "tvl_usd": 50_000_000,
        "is_stablecoin": True,
        "sigma": 1.5,
    }
    defaults.update(overrides)
    return VaultSnapshot(**defaults)


@pytest.fixture
def stacker():
    return YieldStacker()


class TestOpportunityEvaluation:
    def test_conservative_blocked(self, stacker):
        """Conservative profile should never allow stacking."""
        vault = _make_vault(apy_total=10.0)
        opp = stacker.evaluate_opportunity(vault, RiskProfile.CONSERVATIVE, 10_000)
        assert opp is None

    def test_spread_too_low_rejected(self, stacker):
        """Vault with spread < 2% should be rejected."""
        vault = _make_vault(apy_total=5.0)  # 5% - 4.5% borrow = 0.5% spread
        opp = stacker.evaluate_opportunity(vault, RiskProfile.AGGRESSIVE, 10_000)
        assert opp is None

    def test_viable_opportunity(self, stacker):
        """Vault with good spread should produce a viable opportunity."""
        vault = _make_vault(apy_total=10.0, deposit_token="USDC")
        opp = stacker.evaluate_opportunity(vault, RiskProfile.AGGRESSIVE, 10_000)
        assert opp is not None
        assert opp.is_viable is True
        assert opp.net_apy > opp.base_apy
        assert opp.spread > 2.0
        assert opp.health_factor >= MIN_HEALTH_FACTOR[RiskProfile.AGGRESSIVE]

    def test_net_apy_higher_than_base(self, stacker):
        """Net APY should always exceed base APY for viable opportunities."""
        vault = _make_vault(apy_total=12.0)
        opp = stacker.evaluate_opportunity(vault, RiskProfile.AGGRESSIVE, 10_000)
        assert opp is not None
        assert opp.net_apy > opp.base_apy
        assert opp.boost_pct > 0

    def test_health_factor_varies_by_profile(self, stacker):
        vault = _make_vault(apy_total=12.0)
        balanced = stacker.evaluate_opportunity(vault, RiskProfile.BALANCED, 10_000)
        aggressive = stacker.evaluate_opportunity(vault, RiskProfile.AGGRESSIVE, 10_000)
        degen = stacker.evaluate_opportunity(vault, RiskProfile.DEGEN, 10_000)
        # More conservative profiles should have higher health factor
        assert balanced.health_factor > aggressive.health_factor
        assert aggressive.health_factor > degen.health_factor

    def test_zero_apy_rejected(self, stacker):
        vault = _make_vault(apy_total=0)
        opp = stacker.evaluate_opportunity(vault, RiskProfile.AGGRESSIVE, 10_000)
        assert opp is None

    def test_borrow_rate_override(self, stacker):
        vault = _make_vault(apy_total=12.0)
        # With 9% borrow rate, spread = 3%, should still be viable
        opp = stacker.evaluate_opportunity(
            vault, RiskProfile.AGGRESSIVE, 10_000, borrow_rate_override=9.0
        )
        assert opp is not None
        assert opp.borrow_rate == 9.0

    def test_risk_notes_populated(self, stacker):
        vault = _make_vault(apy_total=10.0, sigma=8.0, is_stablecoin=False)
        opp = stacker.evaluate_opportunity(vault, RiskProfile.AGGRESSIVE, 10_000)
        if opp:
            assert len(opp.risk_notes) > 0

    def test_no_lending_market_flagged(self, stacker):
        """Chains without Aave V3 should be flagged in risk notes."""
        vault = _make_vault(chain="Sonic", apy_total=12.0)
        opp = stacker.evaluate_opportunity(vault, RiskProfile.AGGRESSIVE, 10_000)
        if opp:
            has_warning = any("No Aave V3" in note for note in opp.risk_notes)
            assert has_warning


class TestFindOpportunities:
    def test_sort_by_net_apy(self, stacker):
        vaults = [
            _make_vault(vault_id="low", apy_total=7.0),
            _make_vault(vault_id="high", apy_total=20.0),
            _make_vault(vault_id="mid", apy_total=12.0),
        ]
        opps = stacker.find_opportunities(vaults, RiskProfile.AGGRESSIVE, 10_000)
        if len(opps) >= 2:
            for i in range(len(opps) - 1):
                assert opps[i].net_apy >= opps[i + 1].net_apy


class TestPositionLifecycle:
    @pytest.mark.asyncio
    async def test_open_position(self, stacker):
        vault = _make_vault(apy_total=10.0)
        pos = await stacker.open_position(
            vault, RiskProfile.AGGRESSIVE, 10_000, "0x0000"
        )
        assert pos.status == StackStatus.ACTIVE
        assert pos.net_apy > 0
        assert pos.borrow_amount > 0
        assert pos.health_factor > 1.0

    @pytest.mark.asyncio
    async def test_health_check(self, stacker):
        vault = _make_vault(apy_total=10.0)
        pos = await stacker.open_position(
            vault, RiskProfile.AGGRESSIVE, 10_000, "0x0000"
        )
        health = await stacker.check_health(pos.position_id)
        assert "health_factor" in health
        assert health["needs_deleverage"] is False

    @pytest.mark.asyncio
    async def test_deleverage(self, stacker):
        vault = _make_vault(apy_total=10.0)
        pos = await stacker.open_position(
            vault, RiskProfile.AGGRESSIVE, 10_000, "0x0000"
        )
        result = await stacker.deleverage(pos.position_id)
        assert result["borrow_remaining"] == 0
        assert "deleveraged" in result["message"]

    @pytest.mark.asyncio
    async def test_close_position(self, stacker):
        vault = _make_vault(apy_total=10.0)
        pos = await stacker.open_position(
            vault, RiskProfile.AGGRESSIVE, 10_000, "0x0000"
        )
        result = await stacker.close_position(pos.position_id)
        assert result["status"] == "closed"

    @pytest.mark.asyncio
    async def test_close_nonexistent(self, stacker):
        result = await stacker.close_position("nonexistent")
        assert "error" in result

    @pytest.mark.asyncio
    async def test_positions_summary(self, stacker):
        vault = _make_vault(apy_total=10.0)
        await stacker.open_position(vault, RiskProfile.AGGRESSIVE, 10_000, "0x0000")
        summary = stacker.positions_summary
        assert summary["active"] == 1
        assert summary["total_deposited"] == 10_000
        assert summary["leverage_ratio"] > 1.0


class TestHealthMonitorIntegration:
    def test_stacking_health_alerts(self):
        from yield_pilot.execution.health_monitor import HealthMonitor

        monitor = HealthMonitor()
        # Simulate a position with low health factor
        pos = StackPosition(
            position_id="p1",
            vault_id="v1",
            chain="Ethereum",
            protocol="morpho",
            deposit_amount=10_000,
            deposit_token="USDC",
            supply_apy=8.0,
            receipt_token="mUSDC",
            collateral_amount=10_000,
            borrow_amount=7_000,
            borrow_apy=5.0,
            ltv_used=0.70,
            redeposit_amount=7_000,
            redeposit_receipt=7_000,
            health_factor=1.15,  # Below 1.3 threshold
            min_health_factor=1.3,
            status=StackStatus.ACTIVE,
        )
        alerts = monitor.check_stacking_positions([pos])
        assert len(alerts) == 1
        assert alerts[0].alert_type == "health_factor"
        assert alerts[0].severity == "critical"
        assert alerts[0].action == "emergency_deleverage"

    def test_healthy_position_no_alerts(self):
        from yield_pilot.execution.health_monitor import HealthMonitor

        monitor = HealthMonitor()
        pos = StackPosition(
            position_id="p1",
            vault_id="v1",
            chain="Ethereum",
            protocol="morpho",
            deposit_amount=10_000,
            deposit_token="USDC",
            supply_apy=8.0,
            receipt_token="mUSDC",
            collateral_amount=10_000,
            borrow_amount=5_000,
            borrow_apy=5.0,
            ltv_used=0.50,
            redeposit_amount=5_000,
            redeposit_receipt=5_000,
            health_factor=1.8,  # Well above threshold
            min_health_factor=1.3,
            status=StackStatus.ACTIVE,
        )
        alerts = monitor.check_stacking_positions([pos])
        assert len(alerts) == 0
