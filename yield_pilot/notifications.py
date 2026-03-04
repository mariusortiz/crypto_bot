"""Notification system — Telegram, email, and webhook alerts.

Sends alerts for:
  - Emergency stops
  - Health critical alerts (TVL crash, depeg, exploit)
  - Rebalance events
  - New high-APY opportunities
  - Daily portfolio summaries
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any

import httpx
import structlog

logger = structlog.get_logger()


class NotificationLevel(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class NotificationChannel(str, Enum):
    TELEGRAM = "telegram"
    WEBHOOK = "webhook"
    EMAIL = "email"


@dataclass
class Notification:
    """A notification to be sent."""
    title: str
    message: str
    level: NotificationLevel = NotificationLevel.INFO
    data: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=datetime.utcnow)

    def to_telegram_text(self) -> str:
        """Format for Telegram (Markdown v2)."""
        emoji = {"info": "\u2139\ufe0f", "warning": "\u26a0\ufe0f", "critical": "\U0001f6a8"}.get(
            self.level.value, ""
        )
        lines = [
            f"{emoji} *{self._escape_md(self.title)}*",
            "",
            self._escape_md(self.message),
        ]

        if self.data:
            lines.append("")
            for k, v in self.data.items():
                lines.append(f"`{k}`: {self._escape_md(str(v))}")

        lines.append(f"\n_{self._escape_md(self.timestamp.strftime('%Y-%m-%d %H:%M UTC'))}_")
        return "\n".join(lines)

    def to_webhook_payload(self) -> dict:
        """Format for generic webhook (JSON)."""
        return {
            "title": self.title,
            "message": self.message,
            "level": self.level.value,
            "data": self.data,
            "timestamp": self.timestamp.isoformat(),
            "source": "yieldpilot",
        }

    @staticmethod
    def _escape_md(text: str) -> str:
        """Escape Telegram MarkdownV2 special characters."""
        special = r"_*[]()~`>#+-=|{}.!"
        for ch in special:
            text = text.replace(ch, f"\\{ch}")
        return text


@dataclass
class ChannelConfig:
    """Configuration for a notification channel."""
    channel: NotificationChannel
    enabled: bool = True
    min_level: NotificationLevel = NotificationLevel.WARNING

    # Telegram
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # Webhook
    webhook_url: str = ""
    webhook_headers: dict[str, str] = field(default_factory=dict)

    # Email (via webhook — e.g., SendGrid, Mailgun)
    email_api_url: str = ""
    email_api_key: str = ""
    email_from: str = "alerts@yieldpilot.ai"
    email_to: str = ""


class NotificationManager:
    """Manages and dispatches notifications across channels.

    Usage:
        nm = NotificationManager()
        nm.add_channel(ChannelConfig(
            channel=NotificationChannel.TELEGRAM,
            telegram_bot_token="123:ABC...",
            telegram_chat_id="-1001234567890",
        ))

        await nm.send(Notification(
            title="Emergency Stop",
            message="TVL crashed 50% on Aave V3 USDC pool",
            level=NotificationLevel.CRITICAL,
            data={"chain": "ethereum", "vault_id": "aave-usdc"},
        ))
    """

    def __init__(self):
        self._channels: list[ChannelConfig] = []
        self._history: list[dict] = []  # Recent notifications
        self._rate_limit: dict[str, datetime] = {}  # Dedup
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=10.0)
        return self._client

    def add_channel(self, config: ChannelConfig) -> None:
        """Add a notification channel."""
        self._channels.append(config)
        logger.info(
            "notifications.channel_added",
            channel=config.channel.value,
            min_level=config.min_level.value,
        )

    def remove_channel(self, channel: NotificationChannel) -> None:
        """Remove all channels of a given type."""
        self._channels = [c for c in self._channels if c.channel != channel]

    async def send(self, notification: Notification) -> dict[str, bool]:
        """Send notification to all eligible channels.

        Returns: {channel_name: success}
        """
        # Rate limit: same title within 5 minutes → skip
        dedup_key = f"{notification.title}:{notification.level.value}"
        now = datetime.utcnow()
        if dedup_key in self._rate_limit:
            from datetime import timedelta
            if now - self._rate_limit[dedup_key] < timedelta(minutes=5):
                logger.debug("notifications.rate_limited", title=notification.title)
                return {}
        self._rate_limit[dedup_key] = now

        level_order = {
            NotificationLevel.INFO: 0,
            NotificationLevel.WARNING: 1,
            NotificationLevel.CRITICAL: 2,
        }

        results: dict[str, bool] = {}
        tasks = []

        for config in self._channels:
            if not config.enabled:
                continue
            if level_order.get(notification.level, 0) < level_order.get(config.min_level, 0):
                continue

            tasks.append(self._dispatch(config, notification))

        if tasks:
            outcomes = await asyncio.gather(*tasks, return_exceptions=True)
            for config, outcome in zip(
                [c for c in self._channels if c.enabled], outcomes
            ):
                if isinstance(outcome, Exception):
                    results[config.channel.value] = False
                    logger.error(
                        "notifications.send_error",
                        channel=config.channel.value,
                        error=str(outcome),
                    )
                else:
                    results[config.channel.value] = outcome

        # Log to history
        self._history.append({
            "title": notification.title,
            "level": notification.level.value,
            "channels": results,
            "timestamp": now.isoformat(),
        })
        if len(self._history) > 200:
            self._history = self._history[-200:]

        return results

    async def _dispatch(self, config: ChannelConfig, notification: Notification) -> bool:
        """Dispatch to a specific channel."""
        if config.channel == NotificationChannel.TELEGRAM:
            return await self._send_telegram(config, notification)
        elif config.channel == NotificationChannel.WEBHOOK:
            return await self._send_webhook(config, notification)
        elif config.channel == NotificationChannel.EMAIL:
            return await self._send_email(config, notification)
        return False

    async def _send_telegram(self, config: ChannelConfig, notification: Notification) -> bool:
        """Send via Telegram Bot API."""
        if not config.telegram_bot_token or not config.telegram_chat_id:
            return False

        client = await self._get_client()
        url = f"https://api.telegram.org/bot{config.telegram_bot_token}/sendMessage"
        payload = {
            "chat_id": config.telegram_chat_id,
            "text": notification.to_telegram_text(),
            "parse_mode": "MarkdownV2",
            "disable_web_page_preview": True,
        }

        try:
            resp = await client.post(url, json=payload)
            success = resp.status_code == 200
            if not success:
                logger.warning("notifications.telegram_error", status=resp.status_code)
            return success
        except Exception as e:
            logger.error("notifications.telegram_error", error=str(e))
            return False

    async def _send_webhook(self, config: ChannelConfig, notification: Notification) -> bool:
        """Send to a generic webhook URL."""
        if not config.webhook_url:
            return False

        client = await self._get_client()
        headers = {"Content-Type": "application/json", **config.webhook_headers}

        try:
            resp = await client.post(
                config.webhook_url,
                json=notification.to_webhook_payload(),
                headers=headers,
            )
            return 200 <= resp.status_code < 300
        except Exception as e:
            logger.error("notifications.webhook_error", error=str(e))
            return False

    async def _send_email(self, config: ChannelConfig, notification: Notification) -> bool:
        """Send email via API (SendGrid/Mailgun style)."""
        if not config.email_api_url or not config.email_to:
            return False

        client = await self._get_client()

        # Generic email API payload (SendGrid-compatible)
        payload = {
            "personalizations": [
                {"to": [{"email": config.email_to}]}
            ],
            "from": {"email": config.email_from, "name": "YieldPilot Alerts"},
            "subject": f"[YieldPilot {notification.level.value.upper()}] {notification.title}",
            "content": [
                {
                    "type": "text/plain",
                    "value": f"{notification.message}\n\n"
                    + "\n".join(f"{k}: {v}" for k, v in notification.data.items()),
                }
            ],
        }

        headers = {
            "Authorization": f"Bearer {config.email_api_key}",
            "Content-Type": "application/json",
        }

        try:
            resp = await client.post(config.email_api_url, json=payload, headers=headers)
            return 200 <= resp.status_code < 300
        except Exception as e:
            logger.error("notifications.email_error", error=str(e))
            return False

    def get_history(self, limit: int = 50) -> list[dict]:
        """Get recent notification history."""
        return self._history[-limit:]

    async def close(self) -> None:
        """Close HTTP client."""
        if self._client:
            await self._client.aclose()
            self._client = None


# ── Convenience builders ───────────────────────────────

def emergency_notification(reason: str, details: str) -> Notification:
    """Build an emergency stop notification."""
    return Notification(
        title="EMERGENCY STOP",
        message=f"All execution halted: {details}",
        level=NotificationLevel.CRITICAL,
        data={"reason": reason},
    )


def health_alert_notification(alert_type: str, vault_id: str, message: str) -> Notification:
    """Build a health alert notification."""
    return Notification(
        title=f"Health Alert: {alert_type.replace('_', ' ').title()}",
        message=message,
        level=NotificationLevel.WARNING,
        data={"vault_id": vault_id, "alert_type": alert_type},
    )


def rebalance_notification(
    profile: str, allocations: int, weighted_apy: float
) -> Notification:
    """Build a rebalance completion notification."""
    return Notification(
        title="Portfolio Rebalanced",
        message=f"Profile: {profile} | {allocations} positions | Weighted APY: {weighted_apy:.1f}%",
        level=NotificationLevel.INFO,
        data={"profile": profile, "allocations": allocations, "weighted_apy": weighted_apy},
    )


def opportunity_notification(
    vault_name: str, chain: str, apy: float, protocol: str
) -> Notification:
    """Build a new opportunity notification."""
    return Notification(
        title="New High-APY Opportunity",
        message=f"{vault_name} on {chain} ({protocol}) — APY: {apy:.1f}%",
        level=NotificationLevel.INFO,
        data={"chain": chain, "protocol": protocol, "apy": apy},
    )


# ── Global singleton ──────────────────────────────────

_manager: NotificationManager | None = None


def get_notification_manager() -> NotificationManager:
    """Get or create the global notification manager."""
    global _manager
    if _manager is None:
        _manager = NotificationManager()
    return _manager
