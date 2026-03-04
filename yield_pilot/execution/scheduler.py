"""Scheduler — automated pipeline execution on configurable intervals."""

from __future__ import annotations

import asyncio
from datetime import datetime

import structlog

from yield_pilot.config import RiskProfile, settings
from yield_pilot.execution.health_monitor import HealthMonitor
from yield_pilot.orchestrator import Orchestrator

logger = structlog.get_logger()


class PipelineScheduler:
    """Runs the YieldPilot pipeline on schedule.

    Intervals:
    - Collect: every 15 minutes (DefiLlama) to 30 minutes (Beefy/Yearn)
    - Predict: every hour
    - Score + Allocate: every hour
    - Health check: every 5 minutes
    - Full rebalance evaluation: every 4 hours (degen) to 24 hours (conservative)
    """

    def __init__(
        self,
        profile: RiskProfile = RiskProfile.BALANCED,
        deposit_usd: float = 10_000,
    ):
        self.profile = profile
        self.deposit_usd = deposit_usd
        self.orchestrator = Orchestrator()
        self.health_monitor = HealthMonitor()
        self._running = False
        self._tasks: list[asyncio.Task] = []
        self._cycle_count = 0
        self._last_cycle: datetime | None = None

    async def start(self):
        """Start all scheduled tasks."""
        if self._running:
            logger.warning("scheduler.already_running")
            return

        self._running = True
        logger.info(
            "scheduler.starting",
            profile=self.profile.value,
            deposit_usd=self.deposit_usd,
        )

        # Initial run
        await self._run_full_cycle()

        # Schedule recurring tasks
        self._tasks = [
            asyncio.create_task(self._collection_loop()),
            asyncio.create_task(self._prediction_loop()),
            asyncio.create_task(self._health_check_loop()),
        ]

        logger.info("scheduler.started", tasks=len(self._tasks))

    async def stop(self):
        """Stop all scheduled tasks."""
        self._running = False
        for task in self._tasks:
            task.cancel()
        self._tasks.clear()
        logger.info("scheduler.stopped")

    async def _run_full_cycle(self):
        """Run a complete collect → predict → score → allocate cycle."""
        try:
            self._cycle_count += 1
            logger.info("scheduler.cycle_start", cycle=self._cycle_count)

            result = await self.orchestrator.run_full_cycle(
                self.profile, self.deposit_usd
            )

            self._last_cycle = datetime.utcnow()

            logger.info(
                "scheduler.cycle_complete",
                cycle=self._cycle_count,
                vaults=result.get("total_vaults", 0),
                profile=self.profile.value,
            )
            return result

        except Exception as e:
            logger.error("scheduler.cycle_error", error=str(e), cycle=self._cycle_count)
            return None

    async def _collection_loop(self):
        """Collect vault data on interval."""
        while self._running:
            try:
                await asyncio.sleep(settings.orchestrator_interval)
                await self._run_full_cycle()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("scheduler.collection_error", error=str(e))
                await asyncio.sleep(60)  # Retry after 1 min

    async def _prediction_loop(self):
        """Run prediction engine on interval (between full cycles)."""
        while self._running:
            try:
                # Run predictions every 30 min (between hourly full cycles)
                await asyncio.sleep(settings.orchestrator_interval // 2)
                await self.orchestrator.run_predict()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("scheduler.prediction_error", error=str(e))
                await asyncio.sleep(60)

    async def _health_check_loop(self):
        """Run health monitoring every 5 minutes."""
        while self._running:
            try:
                await asyncio.sleep(300)  # 5 minutes
                alerts = await self.health_monitor.check_all()

                if alerts:
                    critical = [a for a in alerts if a.severity == "critical"]
                    if critical:
                        logger.warning(
                            "scheduler.critical_alerts",
                            count=len(critical),
                            alerts=[a.to_dict() for a in critical[:5]],
                        )
                        # In production: trigger emergency exits here
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("scheduler.health_check_error", error=str(e))
                await asyncio.sleep(60)

    @property
    def status(self) -> dict:
        """Current scheduler status."""
        return {
            "running": self._running,
            "profile": self.profile.value,
            "deposit_usd": self.deposit_usd,
            "cycles_completed": self._cycle_count,
            "last_cycle": self._last_cycle.isoformat() if self._last_cycle else None,
            "active_alerts": len(self.health_monitor.active_alerts),
            "critical_alerts": len(self.health_monitor.critical_alerts),
        }
