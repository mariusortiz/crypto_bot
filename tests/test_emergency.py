"""Tests for EmergencyStop circuit breaker."""

import pytest
from yield_pilot.execution.emergency import (
    EmergencyStop,
    StopReason,
    get_emergency_stop,
)


class TestEmergencyStop:
    def setup_method(self):
        self.stop = EmergencyStop(
            max_consecutive_failures=3,
            failure_window_minutes=15,
        )

    def test_initial_state(self):
        assert not self.stop.is_stopped
        assert self.stop.status["stopped"] is False
        assert self.stop.status["reason"] is None

    def test_manual_trigger(self):
        self.stop.trigger(StopReason.MANUAL, "Test stop")
        assert self.stop.is_stopped
        assert self.stop.status["reason"] == "manual"
        assert self.stop.status["details"] == "Test stop"

    def test_resume(self):
        self.stop.trigger(StopReason.MANUAL, "Test stop")
        assert self.stop.is_stopped
        self.stop.resume("Investigation complete")
        assert not self.stop.is_stopped
        assert self.stop.status["reason"] is None

    def test_chain_pause(self):
        assert not self.stop.is_chain_paused("ethereum")
        self.stop.pause_chain("ethereum", "Gas spike")
        assert self.stop.is_chain_paused("ethereum")
        assert not self.stop.is_chain_paused("arbitrum")
        self.stop.resume_chain("ethereum")
        assert not self.stop.is_chain_paused("ethereum")

    def test_vault_pause(self):
        assert not self.stop.is_vault_paused("vault-123")
        self.stop.pause_vault("vault-123", "Suspicious activity")
        assert self.stop.is_vault_paused("vault-123")
        self.stop.resume_vault("vault-123")
        assert not self.stop.is_vault_paused("vault-123")

    def test_global_stop_pauses_all(self):
        """Global stop should pause all chains and vaults."""
        self.stop.trigger(StopReason.EXPLOIT_SUSPECTED, "Major exploit")
        assert self.stop.is_chain_paused("ethereum")
        assert self.stop.is_chain_paused("arbitrum")
        assert self.stop.is_vault_paused("any-vault")

    def test_consecutive_failures_trigger(self):
        """3 failures within window should auto-trigger."""
        assert not self.stop.is_stopped
        self.stop.record_failure("tx reverted")
        assert not self.stop.is_stopped
        self.stop.record_failure("tx reverted")
        assert not self.stop.is_stopped
        triggered = self.stop.record_failure("tx reverted")
        assert triggered
        assert self.stop.is_stopped
        assert self.stop.status["reason"] == "tx_failures"

    def test_success_resets_failures(self):
        """A success should reset the failure counter."""
        self.stop.record_failure("err1")
        self.stop.record_failure("err2")
        self.stop.record_success()  # Reset
        self.stop.record_failure("err3")
        assert not self.stop.is_stopped  # Only 1 failure after reset

    def test_event_log(self):
        self.stop.trigger(StopReason.DEPEG, "USDC depeg")
        self.stop.resume("False alarm")
        events = self.stop.status["recent_events"]
        assert len(events) == 2
        assert events[0]["action"] == "stop"
        assert events[1]["action"] == "resume"

    def test_stop_reasons(self):
        """All stop reasons should work."""
        for reason in StopReason:
            stop = EmergencyStop()
            stop.trigger(reason, f"Test: {reason.value}")
            assert stop.is_stopped
            assert stop.status["reason"] == reason.value

    def test_singleton(self):
        """get_emergency_stop should return same instance."""
        s1 = get_emergency_stop()
        s2 = get_emergency_stop()
        assert s1 is s2
