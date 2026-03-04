"""YieldPilot CLI — run the automated pipeline."""

from __future__ import annotations

import argparse
import asyncio
import sys

import structlog
import uvicorn

from yield_pilot.config import RiskProfile

logger = structlog.get_logger()


def main():
    parser = argparse.ArgumentParser(description="YieldPilot — AI DeFi Yield Optimizer")
    sub = parser.add_subparsers(dest="command")

    # Run full pipeline (scheduler)
    run_parser = sub.add_parser("run", help="Start automated pipeline")
    run_parser.add_argument(
        "--profile", type=str, default="balanced",
        choices=["conservative", "balanced", "aggressive", "degen"],
    )
    run_parser.add_argument("--deposit", type=float, default=10_000)
    run_parser.add_argument("--port", type=int, default=8001)

    # One-shot collect + predict + score
    sub.add_parser("collect", help="Collect vault data once")
    sub.add_parser("predict", help="Run predictions once")
    sub.add_parser("cycle", help="Run full cycle once")

    # API server only
    serve_parser = sub.add_parser("serve", help="Start API server only")
    serve_parser.add_argument("--port", type=int, default=8001)

    args = parser.parse_args()

    if args.command == "run":
        asyncio.run(_run_scheduler(args))
    elif args.command == "collect":
        asyncio.run(_run_collect())
    elif args.command == "predict":
        asyncio.run(_run_predict())
    elif args.command == "cycle":
        asyncio.run(_run_cycle())
    elif args.command == "serve":
        _run_server(args.port)
    else:
        parser.print_help()


async def _run_scheduler(args):
    """Start the scheduler + API server."""
    from yield_pilot.execution.scheduler import PipelineScheduler

    profile = RiskProfile(args.profile)
    scheduler = PipelineScheduler(profile=profile, deposit_usd=args.deposit)

    print(f"Starting YieldPilot scheduler (profile={args.profile}, deposit=${args.deposit:,.0f})")
    print(f"API server on http://localhost:{args.port}")

    # Start scheduler in background
    await scheduler.start()

    # Run API server (blocking)
    config = uvicorn.Config(
        "yield_pilot.api.app:app",
        host="0.0.0.0",
        port=args.port,
        log_level="info",
    )
    server = uvicorn.Server(config)
    try:
        await server.serve()
    finally:
        await scheduler.stop()


async def _run_collect():
    from yield_pilot.orchestrator import Orchestrator
    orch = Orchestrator()
    vaults = await orch.run_collect()
    print(f"Collected {len(vaults)} vaults")


async def _run_predict():
    from yield_pilot.orchestrator import Orchestrator
    orch = Orchestrator()
    await orch.run_collect()
    result = await orch.run_predict()
    print(f"Signals: {result['total_signals']}, Regime: {result.get('regime', {}).get('regime')}")


async def _run_cycle():
    from yield_pilot.orchestrator import Orchestrator
    orch = Orchestrator()
    result = await orch.run_full_cycle()
    print(f"Cycle complete: {result['total_vaults']} vaults, {result['profile']} profile")


def _run_server(port: int):
    print(f"Starting API server on http://localhost:{port}")
    uvicorn.run("yield_pilot.api.app:app", host="0.0.0.0", port=port, reload=True)


if __name__ == "__main__":
    main()
