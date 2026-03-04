"""FastAPI routes for YieldPilot."""

from __future__ import annotations

from fastapi import APIRouter, Query

from yield_pilot.config import RiskProfile
from yield_pilot.orchestrator import Orchestrator

router = APIRouter(prefix="/api/v1", tags=["yield-pilot"])

# Shared orchestrator instance
_orchestrator = Orchestrator()


@router.post("/collect")
async def trigger_collect():
    """Manually trigger data collection from all sources."""
    vaults = await _orchestrator.run_collect()
    return {
        "status": "ok",
        "vaults_collected": len(vaults),
        "sources": _count_by_source(vaults),
    }


@router.get("/vaults")
async def list_vaults(
    profile: RiskProfile = Query(default=RiskProfile.BALANCED),
    deposit_usd: float = Query(default=10_000, ge=100),
    chain: str | None = Query(default=None),
    stablecoin_only: bool = Query(default=False),
    min_apy: float = Query(default=0.0),
    limit: int = Query(default=50, le=200),
):
    """Get scored vaults sorted by composite score for a risk profile."""
    scored = await _orchestrator.run_score(profile, deposit_usd)

    # Apply filters
    if chain:
        scored = [v for v in scored if v["chain"].lower() == chain.lower()]
    if stablecoin_only:
        scored = [v for v in scored if v.get("is_stablecoin")]
    if min_apy > 0:
        scored = [v for v in scored if v["apy_total"] >= min_apy]

    return {
        "profile": profile.value,
        "count": len(scored[:limit]),
        "vaults": scored[:limit],
    }


@router.get("/vaults/degen")
async def list_degen_vaults(
    deposit_usd: float = Query(default=1_000, ge=100),
    limit: int = Query(default=30, le=100),
):
    """Get top degen opportunities (high APY, risk-filtered)."""
    scored = await _orchestrator.run_score(RiskProfile.DEGEN, deposit_usd)

    # Extra degen filters: high APY, reasonable TVL
    degen = [
        v for v in scored
        if v["apy_total"] >= 50.0  # 50%+ APY minimum for degen list
    ]

    return {
        "profile": "degen",
        "count": len(degen[:limit]),
        "vaults": degen[:limit],
    }


@router.post("/cycle")
async def run_full_cycle(
    profile: RiskProfile = Query(default=RiskProfile.BALANCED),
    deposit_usd: float = Query(default=10_000, ge=100),
):
    """Run full collect → score → allocate cycle and return results."""
    result = await _orchestrator.run_full_cycle(profile, deposit_usd)
    return result


@router.get("/allocate")
async def get_allocation(
    profile: RiskProfile = Query(default=RiskProfile.BALANCED),
    deposit_usd: float = Query(default=10_000, ge=100),
):
    """Get optimal portfolio allocation for a risk profile."""
    result = await _orchestrator.run_allocate(profile, deposit_usd)
    return result


@router.get("/degen/scan")
async def degen_scan(
    deposit_usd: float = Query(default=1_000, ge=100),
    limit: int = Query(default=20, le=50),
):
    """Scan for degen opportunities with risk analysis."""
    analyses = await _orchestrator.run_degen_scan(deposit_usd)
    return {
        "total_scanned": len(analyses),
        "enter": sum(1 for a in analyses if a["verdict"] == "ENTER"),
        "watch": sum(1 for a in analyses if a["verdict"] == "WATCH"),
        "skip": sum(1 for a in analyses if a["verdict"] == "SKIP"),
        "opportunities": analyses[:limit],
    }


@router.post("/predict")
async def run_predictions():
    """Run prediction engine (quantitative + AI) on cached vaults."""
    result = await _orchestrator.run_predict()
    return result


@router.get("/predictions/{vault_id}")
async def get_vault_predictions(vault_id: str):
    """Get active prediction signals for a specific vault."""
    from yield_pilot.db.session import async_session
    from yield_pilot.db.repository import VaultRepository

    async with async_session() as session:
        repo = VaultRepository(session)
        signals = await repo.get_active_signals(vault_id)

    # Also fuse them
    from yield_pilot.prediction.signal_fusion import SignalFusion
    fusion = SignalFusion()
    fused = fusion.fuse_for_vault(vault_id, signals)

    return {
        "vault_id": vault_id,
        "active_signals": len(signals),
        "signals": [
            {
                "source": s.source,
                "direction": s.direction,
                "confidence": s.confidence,
                "magnitude": s.magnitude,
                "timeline": s.timeline,
                "reasoning": s.reasoning,
                "expires_at": s.expires_at.isoformat(),
            }
            for s in signals
        ],
        "fused": fused.to_dict() if fused else None,
    }


@router.get("/signals/active")
async def get_active_signals(
    limit: int = Query(default=50, le=200),
):
    """Get all active (non-expired) prediction signals."""
    from yield_pilot.db.session import async_session
    from yield_pilot.db.repository import VaultRepository

    async with async_session() as session:
        repo = VaultRepository(session)
        signals = await repo.get_active_signals()

    return {
        "total": len(signals),
        "signals": [
            {
                "source": s.source,
                "vault_id": s.vault_id,
                "direction": s.direction,
                "confidence": s.confidence,
                "magnitude": s.magnitude,
                "reasoning": s.reasoning,
            }
            for s in signals[:limit]
        ],
    }


@router.get("/regime")
async def get_market_regime():
    """Get current detected market regime."""
    regime = _orchestrator.quantitative_engine.current_regime
    if not regime:
        return {"regime": "unknown", "message": "Run /predict first to detect regime"}
    return regime.to_dict()


@router.get("/stats")
async def market_stats():
    """Get aggregate market statistics."""
    from yield_pilot.db.session import async_session
    from yield_pilot.db.repository import VaultRepository

    async with async_session() as session:
        repo = VaultRepository(session)
        vaults = await repo.get_latest_snapshots()

    return _orchestrator._compute_market_stats(vaults)


@router.get("/profiles")
async def list_profiles():
    """Get available risk profiles with their parameters."""
    from yield_pilot.config import PROFILE_WEIGHTS, PROFILE_CONSTRAINTS

    profiles = {}
    for profile in RiskProfile:
        weights = PROFILE_WEIGHTS[profile]
        constraints = PROFILE_CONSTRAINTS[profile]
        profiles[profile.value] = {
            "weights": {
                "yield": weights.yield_w,
                "stability": weights.stability,
                "risk": weights.risk,
                "momentum": weights.momentum,
                "liquidity": weights.liquidity,
                "prediction": weights.prediction,
            },
            "constraints": {
                "risk_aversion": constraints.risk_aversion,
                "max_allocation_per_vault": constraints.max_allocation_per_vault,
                "min_tvl": constraints.min_tvl,
                "min_vaults": constraints.min_vaults,
                "max_vaults": constraints.max_vaults,
                "stablecoin_min_pct": constraints.stablecoin_min_pct,
                "cross_chain": constraints.cross_chain,
                "apy_target": constraints.apy_target_label,
            },
        }

    return profiles


@router.get("/vault/{vault_id}/history")
async def vault_history(vault_id: str, days: int = Query(default=30, le=90)):
    """Get historical APY/TVL data for a specific vault."""
    from yield_pilot.db.session import async_session
    from yield_pilot.db.repository import VaultRepository

    async with async_session() as session:
        repo = VaultRepository(session)
        history = await repo.get_vault_history(vault_id, days)

    return {
        "vault_id": vault_id,
        "data_points": len(history),
        "history": [
            {
                "apy_total": h.apy_total,
                "apy_base": h.apy_base,
                "tvl_usd": h.tvl_usd,
                "timestamp": h.updated_at.isoformat(),
            }
            for h in history
        ],
    }


@router.get("/health")
async def health_check():
    """Run health monitoring on all tracked vaults."""
    from yield_pilot.execution.health_monitor import HealthMonitor

    monitor = HealthMonitor()
    alerts = await monitor.check_all()

    return {
        "total_alerts": len(alerts),
        "critical": sum(1 for a in alerts if a.severity == "critical"),
        "warnings": sum(1 for a in alerts if a.severity == "warning"),
        "alerts": [a.to_dict() for a in alerts[:50]],
    }


@router.get("/bridge/quote")
async def get_bridge_quote(
    from_chain: str = Query(...),
    to_chain: str = Query(...),
    token: str = Query(default="USDC"),
    amount_usd: float = Query(default=1000, ge=10),
):
    """Get a cross-chain bridge quote via Li.Fi."""
    from yield_pilot.execution.bridge import BridgeExecutor

    bridge = BridgeExecutor()
    # For quotes we use a placeholder address and native token representations
    quote = await bridge.get_quote(
        from_chain=from_chain,
        to_chain=to_chain,
        from_token=token,
        to_token=token,
        amount=str(int(amount_usd * 1e6)),  # USDC = 6 decimals
        from_address="0x0000000000000000000000000000000000000000",
    )
    await bridge.close()

    if not quote:
        return {"error": f"No bridge route found for {from_chain} → {to_chain}"}
    return quote.to_dict()


@router.get("/chains")
async def list_chains():
    """List supported chains with RPC configuration."""
    from yield_pilot.execution.networks import CHAIN_CONFIGS
    return {
        name: {
            "chain_id": cfg.chain_id,
            "native_symbol": cfg.native_symbol,
            "block_explorer": cfg.block_explorer,
        }
        for name, cfg in CHAIN_CONFIGS.items()
    }


@router.get("/scheduler/status")
async def scheduler_status():
    """Get scheduler status (if running)."""
    return {
        "message": "Scheduler not started. Use CLI: python -m yield_pilot.cli run",
        "available_profiles": [p.value for p in RiskProfile],
    }


@router.get("/stacking/opportunities")
async def stacking_opportunities(
    profile: RiskProfile = Query(default=RiskProfile.AGGRESSIVE),
    deposit_usd: float = Query(default=10_000, ge=100),
    limit: int = Query(default=20, le=50),
):
    """Find yield stacking (recursive lending) opportunities."""
    from yield_pilot.execution.yield_stacker import YieldStacker
    from yield_pilot.db.session import async_session
    from yield_pilot.db.repository import VaultRepository

    async with async_session() as session:
        repo = VaultRepository(session)
        vaults = await repo.get_latest_snapshots()

    stacker = YieldStacker()
    opportunities = stacker.find_opportunities(vaults, profile, deposit_usd)

    return {
        "profile": profile.value,
        "deposit_usd": deposit_usd,
        "total_opportunities": len(opportunities),
        "opportunities": [o.to_dict() for o in opportunities[:limit]],
    }


@router.get("/stacking/evaluate/{vault_id}")
async def evaluate_stacking(
    vault_id: str,
    profile: RiskProfile = Query(default=RiskProfile.AGGRESSIVE),
    deposit_usd: float = Query(default=10_000, ge=100),
):
    """Evaluate yield stacking viability for a specific vault."""
    from yield_pilot.execution.yield_stacker import YieldStacker
    from yield_pilot.db.session import async_session
    from yield_pilot.db.repository import VaultRepository

    async with async_session() as session:
        repo = VaultRepository(session)
        vaults = await repo.get_latest_snapshots()

    vault = next((v for v in vaults if v.vault_id == vault_id), None)
    if not vault:
        return {"error": f"Vault {vault_id} not found"}

    stacker = YieldStacker()
    opp = stacker.evaluate_opportunity(vault, profile, deposit_usd)

    if not opp:
        return {
            "vault_id": vault_id,
            "is_viable": False,
            "reason": "Spread too low, profile doesn't allow stacking, or no supply APY",
        }

    return opp.to_dict()


# ── Emergency Stop routes ──────────────────────────────

@router.get("/emergency/status")
async def emergency_status():
    """Get current emergency stop status."""
    from yield_pilot.execution.emergency import get_emergency_stop
    stop = get_emergency_stop()
    return stop.status


@router.post("/emergency/trigger")
async def emergency_trigger(
    reason: str = Query(default="manual"),
    details: str = Query(default="Manual emergency stop"),
):
    """Trigger emergency stop (halts all execution)."""
    from yield_pilot.execution.emergency import get_emergency_stop, StopReason
    stop = get_emergency_stop()

    reason_map = {
        "manual": StopReason.MANUAL,
        "health": StopReason.HEALTH_CRITICAL,
        "depeg": StopReason.DEPEG,
        "exploit": StopReason.EXPLOIT_SUSPECTED,
    }
    stop.trigger(reason_map.get(reason, StopReason.MANUAL), details, triggered_by="api")

    # Send notification
    from yield_pilot.notifications import get_notification_manager, emergency_notification
    nm = get_notification_manager()
    await nm.send(emergency_notification(reason, details))

    return stop.status


@router.post("/emergency/resume")
async def emergency_resume(
    reason: str = Query(default="Manual resume after investigation"),
):
    """Resume execution after emergency stop."""
    from yield_pilot.execution.emergency import get_emergency_stop
    stop = get_emergency_stop()
    stop.resume(reason, triggered_by="api")
    return stop.status


@router.post("/emergency/pause-chain")
async def pause_chain(
    chain: str = Query(...),
    reason: str = Query(default="Manual chain pause"),
):
    """Pause execution on a specific chain."""
    from yield_pilot.execution.emergency import get_emergency_stop
    stop = get_emergency_stop()
    stop.pause_chain(chain, reason)
    return {"paused": chain, "reason": reason}


@router.post("/emergency/resume-chain")
async def resume_chain(chain: str = Query(...)):
    """Resume execution on a specific chain."""
    from yield_pilot.execution.emergency import get_emergency_stop
    stop = get_emergency_stop()
    stop.resume_chain(chain)
    return {"resumed": chain}


# ── Whitelist routes ───────────────────────────────────

@router.get("/whitelist")
async def get_whitelist_data():
    """Get whitelisted protocols."""
    from yield_pilot.execution.whitelist import get_whitelist
    wl = get_whitelist()
    return {"whitelist": wl.get_whitelist()}


@router.get("/blacklist")
async def get_blacklist_data():
    """Get blacklisted vaults/protocols."""
    from yield_pilot.execution.whitelist import get_whitelist
    wl = get_whitelist()
    return {"blacklist": wl.get_blacklist()}


@router.post("/whitelist/add")
async def whitelist_add(
    protocol: str = Query(...),
    chains: str = Query(default=""),
    notes: str = Query(default=""),
):
    """Add a protocol to the whitelist."""
    from yield_pilot.execution.whitelist import get_whitelist
    wl = get_whitelist()
    chain_list = [c.strip() for c in chains.split(",") if c.strip()] if chains else []
    wl.add_protocol(protocol, chain_list, notes=notes)
    return {"added": protocol, "chains": chain_list}


@router.post("/blacklist/vault")
async def blacklist_vault(
    vault_id: str = Query(...),
    reason: str = Query(default="Manual blacklist"),
    expires_hours: int = Query(default=0),
):
    """Blacklist a specific vault."""
    from yield_pilot.execution.whitelist import get_whitelist
    wl = get_whitelist()
    wl.blacklist_vault(vault_id, reason, expires_hours=expires_hours or None)
    return {"blacklisted": vault_id, "reason": reason}


@router.post("/blacklist/remove")
async def remove_blacklist(identifier: str = Query(...)):
    """Remove a vault or protocol from the blacklist."""
    from yield_pilot.execution.whitelist import get_whitelist
    wl = get_whitelist()
    wl.unblacklist(identifier)
    return {"unblacklisted": identifier}


@router.get("/whitelist/check")
async def check_whitelist(
    vault_id: str = Query(...),
    protocol: str = Query(...),
    chain: str = Query(...),
):
    """Check if a vault is allowed for execution."""
    from yield_pilot.execution.whitelist import get_whitelist
    wl = get_whitelist()
    allowed = wl.is_allowed(vault_id, protocol, chain)
    return {"vault_id": vault_id, "protocol": protocol, "chain": chain, "allowed": allowed}


# ── Notification routes ────────────────────────────────

@router.get("/notifications/history")
async def notification_history(limit: int = Query(default=50, le=200)):
    """Get recent notification history."""
    from yield_pilot.notifications import get_notification_manager
    nm = get_notification_manager()
    return {"notifications": nm.get_history(limit)}


@router.post("/notifications/configure/telegram")
async def configure_telegram(
    bot_token: str = Query(...),
    chat_id: str = Query(...),
    min_level: str = Query(default="warning"),
):
    """Configure Telegram notifications."""
    from yield_pilot.notifications import (
        get_notification_manager,
        ChannelConfig,
        NotificationChannel,
        NotificationLevel,
    )
    nm = get_notification_manager()
    level_map = {
        "info": NotificationLevel.INFO,
        "warning": NotificationLevel.WARNING,
        "critical": NotificationLevel.CRITICAL,
    }
    nm.add_channel(
        ChannelConfig(
            channel=NotificationChannel.TELEGRAM,
            telegram_bot_token=bot_token,
            telegram_chat_id=chat_id,
            min_level=level_map.get(min_level, NotificationLevel.WARNING),
        )
    )
    return {"status": "configured", "channel": "telegram", "min_level": min_level}


@router.post("/notifications/configure/webhook")
async def configure_webhook(
    url: str = Query(...),
    min_level: str = Query(default="warning"),
):
    """Configure webhook notifications."""
    from yield_pilot.notifications import (
        get_notification_manager,
        ChannelConfig,
        NotificationChannel,
        NotificationLevel,
    )
    nm = get_notification_manager()
    level_map = {
        "info": NotificationLevel.INFO,
        "warning": NotificationLevel.WARNING,
        "critical": NotificationLevel.CRITICAL,
    }
    nm.add_channel(
        ChannelConfig(
            channel=NotificationChannel.WEBHOOK,
            webhook_url=url,
            min_level=level_map.get(min_level, NotificationLevel.WARNING),
        )
    )
    return {"status": "configured", "channel": "webhook", "url": url}


@router.post("/notifications/test")
async def test_notification():
    """Send a test notification to all configured channels."""
    from yield_pilot.notifications import (
        get_notification_manager,
        Notification,
        NotificationLevel,
    )
    nm = get_notification_manager()
    result = await nm.send(
        Notification(
            title="Test Notification",
            message="YieldPilot notification system is working!",
            level=NotificationLevel.INFO,
            data={"test": True},
        )
    )
    return {"sent_to": result}


# ── Cache routes ───────────────────────────────────────

@router.get("/cache/status")
async def cache_status():
    """Get cache status (Redis or in-memory fallback)."""
    from yield_pilot.cache import get_cache
    cache = get_cache()
    return {
        "backend": "redis" if cache.is_redis else "in_memory",
        "redis_url": "configured",
    }


@router.post("/cache/clear")
async def clear_cache(namespace: str = Query(default="")):
    """Clear cache (all or by namespace)."""
    from yield_pilot.cache import get_cache
    cache = get_cache()
    if namespace:
        count = await cache.clear_namespace(namespace)
        return {"cleared": namespace, "keys_removed": count}
    await cache.clear_all()
    return {"cleared": "all"}


def _count_by_source(vaults) -> dict[str, int]:
    counts: dict[str, int] = {}
    for v in vaults:
        counts[v.source] = counts.get(v.source, 0) + 1
    return counts
