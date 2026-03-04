"""Claude AI Analyzer — governance proposal analysis + incentive detection."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta

import httpx
import structlog

from yield_pilot.config import settings
from yield_pilot.models import PredictionSignal

logger = structlog.get_logger()

# Top protocols to monitor for governance activity
MONITORED_PROTOCOLS = {
    "aave": {
        "governance_url": "https://governance.aave.com",
        "snapshot_space": "aave.eth",
        "forum_url": "https://governance.aave.com/latest.json",
    },
    "compound": {
        "governance_url": "https://compound.finance/governance",
        "snapshot_space": "comp-vote.eth",
    },
    "morpho": {
        "snapshot_space": "morpho.eth",
    },
    "curve": {
        "snapshot_space": "curve.eth",
        "governance_url": "https://gov.curve.fi",
    },
    "balancer": {
        "snapshot_space": "balancer.eth",
    },
    "pendle": {
        "snapshot_space": "pendle-finance.eth",
    },
    "yearn": {
        "snapshot_space": "ybaby.eth",
    },
    "convex": {
        "snapshot_space": "cvx.eth",
    },
    "euler": {
        "snapshot_space": "euler.eth",
    },
    "maker": {
        "snapshot_space": "makerdao.eth",
        "governance_url": "https://vote.makerdao.com",
    },
}

SNAPSHOT_GQL_URL = "https://hub.snapshot.org/graphql"


class GovernanceAnalyzer:
    """Analyzes governance proposals for yield impact using Claude AI."""

    def __init__(self):
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if not self._client:
            self._client = httpx.AsyncClient(timeout=30.0)
        return self._client

    async def analyze_recent_proposals(self) -> list[PredictionSignal]:
        """Fetch and analyze recent governance proposals from Snapshot."""
        if not settings.anthropic_api_key:
            logger.debug("governance.no_api_key", msg="Skipping — no Anthropic API key")
            return []

        signals = []
        proposals = await self._fetch_snapshot_proposals()

        if not proposals:
            return []

        # Batch analyze proposals with Claude
        for proposal in proposals[:10]:  # Limit to 10 most recent
            try:
                signal = await self._analyze_proposal(proposal)
                if signal:
                    signals.append(signal)
            except Exception as e:
                logger.debug("governance.analysis_error", error=str(e))

        logger.info(
            "governance.analysis_complete",
            proposals_fetched=len(proposals),
            signals_generated=len(signals),
        )
        return signals

    async def _fetch_snapshot_proposals(self) -> list[dict]:
        """Fetch recent active proposals from Snapshot for monitored protocols."""
        client = await self._get_client()

        spaces = [
            info["snapshot_space"]
            for info in MONITORED_PROTOCOLS.values()
            if "snapshot_space" in info
        ]

        query = """
        query Proposals($spaces: [String!], $first: Int!, $state: String!) {
            proposals(
                where: { space_in: $spaces, state: $state }
                orderBy: "created"
                orderDirection: desc
                first: $first
            ) {
                id
                title
                body
                space { id name }
                state
                start
                end
                choices
                scores
                scores_total
                created
            }
        }
        """

        try:
            resp = await client.post(
                SNAPSHOT_GQL_URL,
                json={
                    "query": query,
                    "variables": {
                        "spaces": spaces,
                        "first": 20,
                        "state": "active",
                    },
                },
            )
            resp.raise_for_status()
            data = resp.json()
            return data.get("data", {}).get("proposals", [])
        except Exception as e:
            logger.warning("governance.snapshot_fetch_error", error=str(e))

            # Also try closed proposals from last 3 days (recently passed)
            try:
                resp = await client.post(
                    SNAPSHOT_GQL_URL,
                    json={
                        "query": query.replace('state: $state', 'state: "closed"'),
                        "variables": {
                            "spaces": spaces,
                            "first": 10,
                            "state": "closed",
                        },
                    },
                )
                data = resp.json()
                proposals = data.get("data", {}).get("proposals", [])
                # Filter to last 3 days
                cutoff = datetime.utcnow().timestamp() - 3 * 86400
                return [p for p in proposals if p.get("end", 0) > cutoff]
            except Exception:
                return []

    async def _analyze_proposal(self, proposal: dict) -> PredictionSignal | None:
        """Use Claude to analyze a governance proposal's impact on yields."""
        import anthropic

        title = proposal.get("title", "")
        body = proposal.get("body", "")[:3000]  # Limit body size
        space = proposal.get("space", {}).get("name", "Unknown")
        space_id = proposal.get("space", {}).get("id", "")

        # Map snapshot space to protocol
        protocol = space_id.replace(".eth", "").replace("-vote", "").replace("-finance", "")

        prompt = f"""Analyze this DeFi governance proposal for its impact on yield/APY.

Protocol: {space} ({protocol})
Title: {title}
Body: {body}

Respond with ONLY a JSON object (no markdown, no code blocks):
{{
    "impact": "positive" | "negative" | "neutral",
    "magnitude": "high" | "medium" | "low",
    "confidence": 0.0-1.0,
    "affected_keywords": ["list of asset/pool keywords affected, e.g. USDC, WETH, stablecoins"],
    "timeline": "hours" | "days" | "weeks",
    "summary": "One sentence explaining the yield impact"
}}

Focus on: supply cap changes, interest rate model updates, new markets, incentive programs,
fee changes, risk parameter adjustments, and token emissions changes."""

        try:
            client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
            message = await client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=500,
                messages=[{"role": "user", "content": prompt}],
            )

            response_text = message.content[0].text.strip()
            # Parse JSON (handle possible markdown wrapping)
            if response_text.startswith("```"):
                response_text = response_text.split("\n", 1)[1].rsplit("```", 1)[0]
            analysis = json.loads(response_text)

            if analysis.get("impact") == "neutral" and analysis.get("magnitude") == "low":
                return None  # Skip boring proposals

            direction_map = {"positive": "bullish", "negative": "bearish", "neutral": "neutral"}

            return PredictionSignal(
                source="governance",
                vault_id=f"__protocol:{protocol}__",
                direction=direction_map.get(analysis["impact"], "neutral"),
                confidence=min(0.85, float(analysis.get("confidence", 0.5))),
                magnitude=analysis.get("magnitude", "low"),
                timeline=analysis.get("timeline", "weeks"),
                reasoning=f"[{space}] {title} — {analysis.get('summary', 'Governance impact detected')}",
                expires_at=datetime.utcnow() + timedelta(days=7),
            )

        except Exception as e:
            logger.debug("governance.claude_error", error=str(e), title=title[:50])
            return None

    async def close(self):
        if self._client:
            await self._client.aclose()
            self._client = None


class IncentiveDetector:
    """Detects new, ending, or changing incentive programs.

    Uses DefiLlama reward data patterns + Claude for context.
    """

    def detect(self, vaults: list[dict]) -> list[PredictionSignal]:
        """Analyze vault data for incentive program signals.

        Takes the scored vault list (with historical context)
        and detects incentive patterns.
        """
        signals = []

        for vault_data in vaults:
            signal = self._check_incentive_pattern(vault_data)
            if signal:
                signals.append(signal)

        logger.info("incentive.detection_complete", signals=len(signals))
        return signals

    def detect_from_snapshots(
        self, current: list[dict], previous: list[dict] | None = None
    ) -> list[PredictionSignal]:
        """Compare current vs previous snapshots to detect incentive changes.

        This is the main detection method — compares two collection runs
        to find new/ending programs.
        """
        if not previous:
            return []

        signals = []
        prev_map = {v.get("vault_id"): v for v in previous if isinstance(v, dict)}

        for vault in current:
            if not isinstance(vault, dict):
                continue
            vault_id = vault.get("vault_id", "")
            prev = prev_map.get(vault_id)
            if not prev:
                continue

            curr_reward = vault.get("apy_reward") or 0
            prev_reward = prev.get("apy_reward") or 0

            # New incentive program detected
            if curr_reward > 5 and prev_reward < 1:
                signals.append(PredictionSignal(
                    source="incentive",
                    vault_id=vault_id,
                    direction="bullish",
                    confidence=0.75,
                    magnitude="high",
                    timeline="days",
                    reasoning=(
                        f"New incentive program detected! "
                        f"Reward APY jumped from {prev_reward:.1f}% to {curr_reward:.1f}%. "
                        f"Early entry opportunity."
                    ),
                    expires_at=datetime.utcnow() + timedelta(hours=72),
                ))

            # Incentive program ending (reward dropping fast)
            elif prev_reward > 10 and curr_reward < prev_reward * 0.3:
                signals.append(PredictionSignal(
                    source="incentive",
                    vault_id=vault_id,
                    direction="bearish",
                    confidence=0.7,
                    magnitude="high",
                    timeline="hours",
                    reasoning=(
                        f"Incentive program ending! "
                        f"Reward APY dropped from {prev_reward:.1f}% to {curr_reward:.1f}% "
                        f"({(1 - curr_reward/prev_reward)*100:.0f}% decline). Plan exit."
                    ),
                    expires_at=datetime.utcnow() + timedelta(hours=24),
                ))

            # Reward increasing (program boosted or renewed)
            elif curr_reward > prev_reward * 1.5 and prev_reward > 5:
                signals.append(PredictionSignal(
                    source="incentive",
                    vault_id=vault_id,
                    direction="bullish",
                    confidence=0.6,
                    magnitude="medium",
                    timeline="days",
                    reasoning=(
                        f"Incentive boost! Reward APY up from {prev_reward:.1f}% "
                        f"to {curr_reward:.1f}%. Possible program renewal."
                    ),
                    expires_at=datetime.utcnow() + timedelta(hours=48),
                ))

        logger.info("incentive.snapshot_compare", signals=len(signals))
        return signals

    def _check_incentive_pattern(self, vault: dict) -> PredictionSignal | None:
        """Check a single vault for incentive-related patterns."""
        apy_reward = vault.get("apy_reward") or 0
        apy_base = vault.get("apy_base") or 0
        apy_total = vault.get("apy_total") or 0

        if apy_total <= 0:
            return None

        # Extremely reward-heavy vault → fragile, unsustainable
        if apy_reward > 0 and apy_total > 0:
            reward_ratio = apy_reward / apy_total
            if reward_ratio > 0.9 and apy_reward > 50:
                return PredictionSignal(
                    source="incentive",
                    vault_id=vault.get("vault_id", ""),
                    direction="bearish",
                    confidence=0.65,
                    magnitude="medium",
                    timeline="days",
                    reasoning=(
                        f"Yield is {reward_ratio*100:.0f}% from rewards ({apy_reward:.0f}% reward vs "
                        f"{apy_base:.1f}% base). Highly fragile — exits needed when incentives end."
                    ),
                    expires_at=datetime.utcnow() + timedelta(hours=48),
                )

        return None


class ClaudeAnalyzer:
    """Top-level Claude AI analysis coordinator."""

    def __init__(self):
        self.governance = GovernanceAnalyzer()
        self.incentive = IncentiveDetector()

    async def analyze_all(
        self,
        vaults: list[dict],
        previous_vaults: list[dict] | None = None,
    ) -> list[PredictionSignal]:
        """Run all Claude-powered analyses."""
        signals = []

        # Run governance and incentive detection concurrently
        gov_task = self.governance.analyze_recent_proposals()
        incentive_signals = self.incentive.detect(vaults)
        signals.extend(incentive_signals)

        # Compare snapshots for incentive changes
        if previous_vaults:
            snapshot_signals = self.incentive.detect_from_snapshots(vaults, previous_vaults)
            signals.extend(snapshot_signals)

        # Await governance (slower — makes API calls)
        try:
            gov_signals = await gov_task
            signals.extend(gov_signals)
        except Exception as e:
            logger.warning("claude.governance_error", error=str(e))

        logger.info(
            "claude.analysis_complete",
            total_signals=len(signals),
            governance=sum(1 for s in signals if s.source == "governance"),
            incentive=sum(1 for s in signals if s.source == "incentive"),
        )
        return signals

    async def close(self):
        await self.governance.close()
