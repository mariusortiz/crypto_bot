"""Emergency Stop — circuit breaker for YieldPilot.

Provides a global kill-switch that halts all execution when triggered.
Reasons to trigger:
  - Critical health alert (TVL crash, depeg, exploit)
  - Manual operator override
  - Consecutive transaction failures
  - Oracle staleness / price feed issues
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Callable, Awaitable

import structlog

logger = structlog.get_logger()


class StopReason(str, Enum):
    MANUAL = "manual"
    HEALTH_CRITICAL = "health_critical"
    TX_FAILURES = "tx_failures"
    DEPEG = "depeg"
    EXPLOIT_SUSPECTED = "exploit_suspected"
    ORACLE_STALE = "oracle_stale"
    GAS_SPIKE = "gas_spike"


@dataclass
class EmergencyEvent:
    """Record of an emergency stop/resume event."""
    action: str  # "stop" or "resume"
    reason: StopReason | str
    details: str
    timestamp: datetime = field(default_factory=datetime.utcnow)
    triggered_by: str = "system"  # "system" or "operator"

    def to_dict(self) -> dict:
        return {
            "action": self.action,
            "reason": self.reason if isinstance(self.reason, str) else self.reason.value,
            "details": self.details,
            "timestamp": self.timestamp.isoformat(),
            "triggered_by": self.triggered_by,
        }


class EmergencyStop:
    """Global circuit breaker for all execution operations.

    Usage:
        stop = EmergencyStop()

        # Check before any execution
        if stop.is_stopped:
            return  # Don't execute

        # Register callbacks
        stop.on_stop(my_callback)

        # Trigger emergency
        stop.trigger(StopReason.EXPLOIT_SUSPECTED, "TVL crashed 80% in 5 minutes")

        # Resume after investigation
        stop.resume("False alarm - protocol migration")
    """

    def __init__(
        self,
        max_consecutive_failures: int = 3,
        failure_window_minutes: int = 15,
        auto_resume_hours: int = 24,
    ):
        self._stopped = False
        self._stop_reason: StopReason | None = None
        self._stop_details: str = ""
        self._stopped_at: datetime | None = None

        # Auto-trigger on consecutive failures
        self._max_failures = max_consecutive_failures
        self._failure_window = timedelta(minutes=failure_window_minutes)
        self._recent_failures: list[datetime] = []

        # Auto-resume after timeout (safety net)
        self._auto_resume_hours = auto_resume_hours

        # Event log
        self._events: list[EmergencyEvent] = []

        # Callbacks
        self._on_stop_callbacks: list[Callable[..., Awaitable]] = []
        self._on_resume_callbacks: list[Callable[..., Awaitable]] = []

        # Paused chains/vaults (granular stops)
        self._paused_chains: set[str] = set()
        self._paused_vaults: set[str] = set()

    @property
    def is_stopped(self) -> bool:
        """Check if global stop is active (auto-resumes after timeout)."""
        if self._stopped and self._stopped_at:
            elapsed = datetime.utcnow() - self._stopped_at
            if elapsed > timedelta(hours=self._auto_resume_hours):
                logger.warning("emergency.auto_resume", hours=self._auto_resume_hours)
                self._stopped = False
                self._log_event("resume", "auto_timeout", "Auto-resumed after timeout")
                return False
        return self._stopped

    @property
    def status(self) -> dict:
        """Get current emergency stop status."""
        return {
            "stopped": self.is_stopped,
            "reason": self._stop_reason.value if self._stop_reason else None,
            "details": self._stop_details,
            "stopped_at": self._stopped_at.isoformat() if self._stopped_at else None,
            "paused_chains": list(self._paused_chains),
            "paused_vaults": list(self._paused_vaults),
            "recent_events": [e.to_dict() for e in self._events[-10:]],
        }

    def trigger(
        self,
        reason: StopReason,
        details: str = "",
        triggered_by: str = "system",
    ) -> None:
        """Trigger global emergency stop."""
        self._stopped = True
        self._stop_reason = reason
        self._stop_details = details
        self._stopped_at = datetime.utcnow()

        self._log_event("stop", reason, details, triggered_by)

        logger.critical(
            "emergency.STOPPED",
            reason=reason.value,
            details=details,
            triggered_by=triggered_by,
        )

        # Fire callbacks (non-blocking)
        asyncio.ensure_future(self._fire_callbacks(self._on_stop_callbacks, reason, details))

    def resume(
        self,
        reason: str = "Manual resume",
        triggered_by: str = "operator",
    ) -> None:
        """Resume execution after emergency stop."""
        if not self._stopped:
            return

        self._stopped = False
        old_reason = self._stop_reason
        self._stop_reason = None
        self._stop_details = ""

        self._log_event("resume", reason, f"Resumed from: {old_reason}", triggered_by)

        logger.info(
            "emergency.RESUMED",
            previous_reason=old_reason.value if old_reason else None,
            resume_reason=reason,
        )

        asyncio.ensure_future(self._fire_callbacks(self._on_resume_callbacks, reason, ""))

    def is_chain_paused(self, chain: str) -> bool:
        """Check if a specific chain is paused."""
        return chain.lower() in self._paused_chains or self.is_stopped

    def is_vault_paused(self, vault_id: str) -> bool:
        """Check if a specific vault is paused."""
        return vault_id in self._paused_vaults or self.is_stopped

    def pause_chain(self, chain: str, reason: str = "") -> None:
        """Pause execution on a specific chain."""
        chain = chain.lower()
        self._paused_chains.add(chain)
        self._log_event("pause_chain", chain, reason)
        logger.warning("emergency.chain_paused", chain=chain, reason=reason)

    def resume_chain(self, chain: str) -> None:
        """Resume execution on a specific chain."""
        self._paused_chains.discard(chain.lower())
        logger.info("emergency.chain_resumed", chain=chain)

    def pause_vault(self, vault_id: str, reason: str = "") -> None:
        """Pause execution for a specific vault."""
        self._paused_vaults.add(vault_id)
        self._log_event("pause_vault", vault_id, reason)
        logger.warning("emergency.vault_paused", vault_id=vault_id, reason=reason)

    def resume_vault(self, vault_id: str) -> None:
        """Resume execution for a specific vault."""
        self._paused_vaults.discard(vault_id)
        logger.info("emergency.vault_resumed", vault_id=vault_id)

    def record_failure(self, error: str = "") -> bool:
        """Record a transaction failure. Returns True if circuit breaker triggers.

        Automatically triggers emergency stop after N consecutive failures
        within the configured window.
        """
        now = datetime.utcnow()
        self._recent_failures.append(now)

        # Clean old failures outside window
        cutoff = now - self._failure_window
        self._recent_failures = [t for t in self._recent_failures if t > cutoff]

        if len(self._recent_failures) >= self._max_failures:
            self.trigger(
                StopReason.TX_FAILURES,
                f"{len(self._recent_failures)} failures in {self._failure_window.seconds // 60}min: {error}",
            )
            self._recent_failures.clear()
            return True

        return False

    def record_success(self) -> None:
        """Record a successful transaction (resets failure counter)."""
        self._recent_failures.clear()

    def on_stop(self, callback: Callable[..., Awaitable]) -> None:
        """Register a callback to be called when emergency stop is triggered."""
        self._on_stop_callbacks.append(callback)

    def on_resume(self, callback: Callable[..., Awaitable]) -> None:
        """Register a callback for when emergency stop is resumed."""
        self._on_resume_callbacks.append(callback)

    def check_health_alerts(self, alerts: list) -> None:
        """Automatically trigger stop based on health monitoring alerts.

        Called by the health monitor after each check cycle.
        """
        critical_alerts = [a for a in alerts if getattr(a, "severity", "") == "critical"]

        if not critical_alerts:
            return

        # Check for exploit patterns
        exploit_alerts = [
            a for a in critical_alerts
            if getattr(a, "alert_type", "") == "anomaly"
            and getattr(a, "action", "") == "emergency_exit"
        ]

        if exploit_alerts:
            details = "; ".join(
                getattr(a, "message", "Unknown") for a in exploit_alerts[:3]
            )
            self.trigger(StopReason.EXPLOIT_SUSPECTED, details)
            return

        # Check for depeg
        depeg_alerts = [
            a for a in critical_alerts
            if getattr(a, "alert_type", "") == "depeg"
        ]
        if depeg_alerts:
            details = "; ".join(
                getattr(a, "message", "Unknown") for a in depeg_alerts[:3]
            )
            self.trigger(StopReason.DEPEG, details)
            return

        # General critical alert — pause affected vaults
        for alert in critical_alerts:
            vault_id = getattr(alert, "vault_id", "")
            if vault_id:
                self.pause_vault(vault_id, getattr(alert, "message", "Critical alert"))

    def _log_event(
        self,
        action: str,
        reason: StopReason | str,
        details: str,
        triggered_by: str = "system",
    ) -> None:
        self._events.append(
            EmergencyEvent(
                action=action,
                reason=reason,
                details=details,
                triggered_by=triggered_by,
            )
        )
        # Keep last 100 events
        if len(self._events) > 100:
            self._events = self._events[-100:]

    async def _fire_callbacks(
        self,
        callbacks: list[Callable[..., Awaitable]],
        reason: StopReason | str,
        details: str,
    ) -> None:
        for cb in callbacks:
            try:
                await cb(reason, details)
            except Exception as e:
                logger.error("emergency.callback_error", error=str(e))


# Global singleton
_emergency_stop: EmergencyStop | None = None


def get_emergency_stop() -> EmergencyStop:
    """Get or create the global EmergencyStop instance."""
    global _emergency_stop
    if _emergency_stop is None:
        _emergency_stop = EmergencyStop()
    return _emergency_stop
