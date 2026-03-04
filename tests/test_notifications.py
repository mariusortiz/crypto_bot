"""Tests for notification system."""

import pytest
from yield_pilot.notifications import (
    Notification,
    NotificationLevel,
    NotificationManager,
    ChannelConfig,
    NotificationChannel,
    emergency_notification,
    health_alert_notification,
    rebalance_notification,
    opportunity_notification,
)


class TestNotification:
    def test_telegram_text(self):
        n = Notification(
            title="Test Alert",
            message="Something happened",
            level=NotificationLevel.WARNING,
            data={"chain": "ethereum"},
        )
        text = n.to_telegram_text()
        assert "Test Alert" in text
        assert "Something happened" in text

    def test_webhook_payload(self):
        n = Notification(
            title="Test",
            message="Message",
            level=NotificationLevel.CRITICAL,
            data={"key": "val"},
        )
        payload = n.to_webhook_payload()
        assert payload["title"] == "Test"
        assert payload["message"] == "Message"
        assert payload["level"] == "critical"
        assert payload["source"] == "yieldpilot"
        assert payload["data"] == {"key": "val"}

    def test_escape_markdown(self):
        """Special characters should be escaped for Telegram."""
        text = Notification._escape_md("Hello *world* [test]")
        assert "\\*" in text
        assert "\\[" in text


class TestNotificationBuilders:
    def test_emergency_notification(self):
        n = emergency_notification("exploit", "TVL crashed")
        assert n.level == NotificationLevel.CRITICAL
        assert "EMERGENCY" in n.title
        assert "TVL crashed" in n.message
        assert n.data["reason"] == "exploit"

    def test_health_alert_notification(self):
        n = health_alert_notification("tvl_crash", "vault-123", "TVL dropped 50%")
        assert n.level == NotificationLevel.WARNING
        assert "TVL dropped 50%" in n.message
        assert n.data["vault_id"] == "vault-123"

    def test_rebalance_notification(self):
        n = rebalance_notification("balanced", 5, 15.5)
        assert n.level == NotificationLevel.INFO
        assert "balanced" in n.message
        assert "15.5%" in n.message

    def test_opportunity_notification(self):
        n = opportunity_notification("USDC Pool", "ethereum", 25.3, "aave-v3")
        assert "USDC Pool" in n.message
        assert "25.3%" in n.message


class TestNotificationManager:
    def setup_method(self):
        self.nm = NotificationManager()

    @pytest.mark.asyncio
    async def test_send_no_channels(self):
        """No channels configured → empty results."""
        n = Notification(title="Test", message="msg", level=NotificationLevel.CRITICAL)
        results = await self.nm.send(n)
        assert results == {}

    @pytest.mark.asyncio
    async def test_rate_limiting(self):
        """Same notification within 5 min should be rate-limited."""
        self.nm.add_channel(
            ChannelConfig(
                channel=NotificationChannel.WEBHOOK,
                webhook_url="http://invalid",
                min_level=NotificationLevel.INFO,
            )
        )
        n = Notification(title="Test", message="msg", level=NotificationLevel.WARNING)
        r1 = await self.nm.send(n)
        r2 = await self.nm.send(n)  # Should be rate-limited
        assert r2 == {}  # Empty because rate limited

    def test_add_remove_channel(self):
        self.nm.add_channel(
            ChannelConfig(channel=NotificationChannel.TELEGRAM)
        )
        assert len(self.nm._channels) == 1
        self.nm.remove_channel(NotificationChannel.TELEGRAM)
        assert len(self.nm._channels) == 0

    @pytest.mark.asyncio
    async def test_history(self):
        """Sent notifications should be logged in history."""
        n = Notification(title="Log This", message="msg", level=NotificationLevel.INFO)
        await self.nm.send(n)
        history = self.nm.get_history()
        assert len(history) == 1
        assert history[0]["title"] == "Log This"

    @pytest.mark.asyncio
    async def test_level_filtering(self):
        """Channels with min_level should filter out lower-level notifications."""
        self.nm.add_channel(
            ChannelConfig(
                channel=NotificationChannel.WEBHOOK,
                webhook_url="http://invalid",
                min_level=NotificationLevel.CRITICAL,
            )
        )
        n = Notification(title="Info", message="msg", level=NotificationLevel.INFO)
        results = await self.nm.send(n)
        assert results == {}  # Filtered out

    @pytest.mark.asyncio
    async def test_close(self):
        await self.nm.close()
        assert self.nm._client is None
