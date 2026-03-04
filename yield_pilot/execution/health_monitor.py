"""Health Monitor — continuous risk monitoring with emergency exit triggers."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import structlog

from yield_pilot.config import settings
from yield_pilot.db.repository import VaultRepository
from yield_pilot.db.session import async_session
from yield_pilot.models import VaultSnapshot

logger = structlog.get_logger()


@dataclass
class HealthAlert:
    """An alert triggered by the health monitor."""
    alert_type: str  # "tvl_crash", "apy_collapse", "anomaly", "depeg"
    severity: str  # "critical", "warning", "info"
    vault_id: str
    message: str
    action: str  # "emergency_exit", "flag_rebalance", "watch"
    triggered_at: datetime = field(default_factory=datetime.utcnow)
    data: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "alert_type": self.alert_type,
            "severity": self.severity,
            "vault_id": self.vault_id,
            "message": self.message,
            "action": self.action,
            "triggered_at": self.triggered_at.isoformat(),
            "data": self.data,
        }


class HealthMonitor:
    """Monitors active positions for risk triggers every 5 minutes.

    Checks:
    1. TVL crash detection (>30% drop in short period)
    2. APY collapse detection (>50% drop from entry APY)
    3. Unusual activity / exploit patterns
    4. Stablecoin depeg risk
    5. Health factor for leveraged positions
    """

    def __init__(self):
        self._alerts: list[HealthAlert] = []
        self._vault_cache: dict[str, VaultSnapshot] = {}

    async def check_all(self, vaults: list[VaultSnapshot] | None = None) -> list[HealthAlert]:
        """Run all health checks on current vault data.

        Can be called with fresh vault data, or loads from DB.
        """
        if not vaults:
            async with async_session() as session:
                repo = VaultRepository(session)
                vaults = await repo.get_latest_snapshots()

        if not vaults:
            return []

        # Build cache for lookups
        current_cache = {v.vault_id: v for v in vaults}
        alerts: list[HealthAlert] = []

        for vault in vaults:
            # Compare with previous data
            prev = self._vault_cache.get(vault.vault_id)

            # 1. TVL crash detection
            tvl_alert = self._check_tvl_crash(vault, prev)
            if tvl_alert:
                alerts.append(tvl_alert)

            # 2. APY collapse
            apy_alert = self._check_apy_collapse(vault, prev)
            if apy_alert:
                alerts.append(apy_alert)

            # 3. Unusual activity
            anomaly_alert = self._check_anomalies(vault, prev)
            if anomaly_alert:
                alerts.append(anomaly_alert)

            # 4. Depeg risk (stablecoins)
            if vault.is_stablecoin:
                depeg_alert = self._check_depeg(vault)
                if depeg_alert:
                    alerts.append(depeg_alert)

        # Update cache for next comparison
        self._vault_cache = current_cache
        self._alerts = alerts

        if alerts:
            critical = sum(1 for a in alerts if a.severity == "critical")
            warning = sum(1 for a in alerts if a.severity == "warning")
            logger.warning(
                "health.alerts_detected",
                total=len(alerts),
                critical=critical,
                warning=warning,
            )

        return alerts

    def _check_tvl_crash(
        self, current: VaultSnapshot, previous: VaultSnapshot | None
    ) -> HealthAlert | None:
        """Detect TVL drops >30% — possible exploit or bank run."""
        # Use 7d trend as proxy (no sub-hourly data yet)
        if current.tvl_trend_7d is not None and current.tvl_trend_7d < -30:
            return HealthAlert(
                alert_type="tvl_crash",
                severity="critical",
                vault_id=current.vault_id,
                message=(
                    f"TVL crashed {current.tvl_trend_7d:.0f}% in 7d. "
                    f"Current: ${current.tvl_usd:,.0f}. Possible exploit or bank run."
                ),
                action="emergency_exit",
                data={
                    "tvl_change_7d": current.tvl_trend_7d,
                    "tvl_current": current.tvl_usd,
                },
            )

        # Compare with cached previous
        if previous and previous.tvl_usd > 0:
            change_pct = (current.tvl_usd - previous.tvl_usd) / previous.tvl_usd
            if change_pct < -settings.emergency_tvl_drop_pct:
                return HealthAlert(
                    alert_type="tvl_crash",
                    severity="critical",
                    vault_id=current.vault_id,
                    message=(
                        f"TVL dropped {change_pct*100:.1f}% since last check. "
                        f"${previous.tvl_usd:,.0f} → ${current.tvl_usd:,.0f}"
                    ),
                    action="emergency_exit",
                    data={
                        "tvl_previous": previous.tvl_usd,
                        "tvl_current": current.tvl_usd,
                        "change_pct": change_pct,
                    },
                )

        return None

    def _check_apy_collapse(
        self, current: VaultSnapshot, previous: VaultSnapshot | None
    ) -> HealthAlert | None:
        """Detect sudden APY drops — incentive program ended or yield compression."""
        if previous and previous.apy_total > 5:
            ratio = current.apy_total / max(previous.apy_total, 0.01)
            if ratio < settings.emergency_apy_drop_factor:
                return HealthAlert(
                    alert_type="apy_collapse",
                    severity="warning",
                    vault_id=current.vault_id,
                    message=(
                        f"APY collapsed {(1-ratio)*100:.0f}%: "
                        f"{previous.apy_total:.1f}% → {current.apy_total:.1f}%"
                    ),
                    action="flag_rebalance",
                    data={
                        "apy_previous": previous.apy_total,
                        "apy_current": current.apy_total,
                        "drop_ratio": ratio,
                    },
                )

        # Also check 7d trend for gradual collapse
        if current.apy_trend_7d is not None and current.apy_trend_7d < -50:
            return HealthAlert(
                alert_type="apy_collapse",
                severity="warning",
                vault_id=current.vault_id,
                message=f"APY declining fast: {current.apy_trend_7d:.0f}% over 7d",
                action="flag_rebalance",
                data={"apy_trend_7d": current.apy_trend_7d},
            )

        return None

    def _check_anomalies(
        self, current: VaultSnapshot, previous: VaultSnapshot | None
    ) -> HealthAlert | None:
        """Detect unusual patterns that might indicate exploits."""
        # Pattern: TVL dropping while APY spiking = possible exploit/manipulation
        if (
            current.tvl_trend_7d is not None
            and current.apy_trend_7d is not None
            and current.tvl_trend_7d < -20
            and current.apy_trend_7d > 100
        ):
            return HealthAlert(
                alert_type="anomaly",
                severity="critical",
                vault_id=current.vault_id,
                message=(
                    f"Suspicious: TVL dropping ({current.tvl_trend_7d:.0f}%) "
                    f"while APY spiking ({current.apy_trend_7d:.0f}%). "
                    f"Possible exploit or manipulation."
                ),
                action="emergency_exit",
                data={
                    "tvl_trend_7d": current.tvl_trend_7d,
                    "apy_trend_7d": current.apy_trend_7d,
                },
            )

        # Pattern: Extremely high APY with very low TVL = honeypot risk
        if current.apy_total > 1000 and current.tvl_usd < 100_000:
            return HealthAlert(
                alert_type="anomaly",
                severity="warning",
                vault_id=current.vault_id,
                message=(
                    f"Honeypot risk: {current.apy_total:.0f}% APY with only "
                    f"${current.tvl_usd:,.0f} TVL"
                ),
                action="watch",
                data={
                    "apy": current.apy_total,
                    "tvl": current.tvl_usd,
                },
            )

        return None

    def _check_depeg(self, vault: VaultSnapshot) -> HealthAlert | None:
        """Check stablecoin depeg risk via APY anomalies.

        A stablecoin vault with sudden APY spike might indicate depeg arbitrage,
        and a vault with collapsing TVL might indicate depeg flight.
        """
        # Stablecoin with extremely high APY = potential depeg arbitrage opportunity
        # which means underlying is depegged
        if vault.apy_total > 50 and vault.is_stablecoin:
            return HealthAlert(
                alert_type="depeg",
                severity="warning",
                vault_id=vault.vault_id,
                message=(
                    f"Stablecoin vault has abnormally high APY ({vault.apy_total:.0f}%). "
                    f"Possible depeg arbitrage — check underlying peg."
                ),
                action="flag_rebalance",
                data={"apy": vault.apy_total},
            )

        # Stablecoin with rapid TVL exodus
        if (
            vault.is_stablecoin
            and vault.tvl_trend_7d is not None
            and vault.tvl_trend_7d < -40
        ):
            return HealthAlert(
                alert_type="depeg",
                severity="critical",
                vault_id=vault.vault_id,
                message=(
                    f"Stablecoin vault TVL exodus: {vault.tvl_trend_7d:.0f}% in 7d. "
                    f"Possible depeg or trust crisis."
                ),
                action="emergency_exit",
                data={"tvl_trend_7d": vault.tvl_trend_7d},
            )

        return None

    def check_stacking_positions(self, positions: list) -> list[HealthAlert]:
        """Check health factor for yield stacking (leveraged) positions."""
        alerts = []
        for pos in positions:
            if pos.health_factor < pos.min_health_factor:
                alerts.append(HealthAlert(
                    alert_type="health_factor",
                    severity="critical",
                    vault_id=pos.vault_id,
                    message=(
                        f"Stacking position HF={pos.health_factor:.2f} below "
                        f"minimum {pos.min_health_factor:.2f}. "
                        f"Borrow: ${pos.borrow_amount:,.0f}, LTV: {pos.ltv_used:.0%}"
                    ),
                    action="emergency_deleverage",
                    data={
                        "position_id": pos.position_id,
                        "health_factor": pos.health_factor,
                        "min_health_factor": pos.min_health_factor,
                        "borrow_amount": pos.borrow_amount,
                        "ltv": pos.ltv_used,
                    },
                ))
            elif pos.health_factor < pos.min_health_factor * 1.1:
                alerts.append(HealthAlert(
                    alert_type="health_factor",
                    severity="warning",
                    vault_id=pos.vault_id,
                    message=(
                        f"Stacking position HF={pos.health_factor:.2f} approaching "
                        f"minimum {pos.min_health_factor:.2f}. Monitor closely."
                    ),
                    action="watch",
                    data={
                        "position_id": pos.position_id,
                        "health_factor": pos.health_factor,
                    },
                ))
        return alerts

    @property
    def active_alerts(self) -> list[HealthAlert]:
        return self._alerts

    @property
    def critical_alerts(self) -> list[HealthAlert]:
        return [a for a in self._alerts if a.severity == "critical"]
