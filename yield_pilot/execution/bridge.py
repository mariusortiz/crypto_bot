"""Cross-chain bridge integration via Li.Fi API."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import httpx
import structlog

from yield_pilot.execution.networks import get_chain_config

logger = structlog.get_logger()

LIFI_API_BASE = "https://li.quest/v1"


@dataclass
class BridgeQuote:
    """Quote for a cross-chain bridge transfer."""
    from_chain: str
    to_chain: str
    from_token: str
    to_token: str
    from_amount: float
    to_amount: float
    to_amount_min: float  # After slippage
    fee_usd: float
    estimated_time_seconds: int
    tool_name: str  # e.g. "stargate", "hop", "across"
    tx_data: dict | None = None  # Raw tx to sign

    def to_dict(self) -> dict:
        return {
            "from_chain": self.from_chain,
            "to_chain": self.to_chain,
            "from_token": self.from_token,
            "to_token": self.to_token,
            "from_amount": self.from_amount,
            "to_amount": round(self.to_amount, 6),
            "to_amount_min": round(self.to_amount_min, 6),
            "fee_usd": round(self.fee_usd, 2),
            "estimated_time_seconds": self.estimated_time_seconds,
            "tool_name": self.tool_name,
        }


@dataclass
class BridgeStatus:
    """Status of an in-progress bridge transfer."""
    status: str  # "PENDING", "DONE", "FAILED"
    substatus: str | None = None
    from_tx: str | None = None
    to_tx: str | None = None
    bridge_tool: str | None = None


class BridgeExecutor:
    """Cross-chain bridge via Li.Fi aggregator.

    Li.Fi aggregates multiple bridges (Stargate, Hop, Across, Connext, etc.)
    and finds the best route based on speed, cost, and available liquidity.

    Flow:
    1. Get quote (best route for chain A → chain B)
    2. Check slippage against max allowed
    3. Execute bridge transaction (user signs)
    4. Poll for completion on destination chain
    """

    def __init__(self):
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if not self._client:
            self._client = httpx.AsyncClient(timeout=30.0)
        return self._client

    async def get_quote(
        self,
        from_chain: str,
        to_chain: str,
        from_token: str,  # Token address on source chain
        to_token: str,  # Token address on dest chain
        amount: str,  # Amount in smallest unit (wei)
        from_address: str,
        slippage: float = 0.005,  # 0.5%
    ) -> BridgeQuote | None:
        """Get best bridge quote from Li.Fi."""
        client = await self._get_client()

        from_config = get_chain_config(from_chain)
        to_config = get_chain_config(to_chain)

        params = {
            "fromChain": str(from_config.chain_id),
            "toChain": str(to_config.chain_id),
            "fromToken": from_token,
            "toToken": to_token,
            "fromAmount": amount,
            "fromAddress": from_address,
            "slippage": str(slippage),
            "order": "CHEAPEST",
        }

        try:
            resp = await client.get(f"{LIFI_API_BASE}/quote", params=params)
            resp.raise_for_status()
            data = resp.json()

            estimate = data.get("estimate", {})
            action = data.get("action", {})
            tool_data = data.get("toolDetails", {})

            from_amount_float = float(estimate.get("fromAmount", 0)) / (10 ** 18)
            to_amount_float = float(estimate.get("toAmount", 0)) / (10 ** 18)
            to_amount_min = float(estimate.get("toAmountMin", 0)) / (10 ** 18)

            # Fee is the difference between from and to amounts (in USD terms)
            fee_costs = estimate.get("feeCosts", [])
            total_fee = sum(float(f.get("amountUSD", 0)) for f in fee_costs)

            gas_costs = estimate.get("gasCosts", [])
            total_gas = sum(float(g.get("amountUSD", 0)) for g in gas_costs)

            return BridgeQuote(
                from_chain=from_chain,
                to_chain=to_chain,
                from_token=action.get("fromToken", {}).get("symbol", from_token),
                to_token=action.get("toToken", {}).get("symbol", to_token),
                from_amount=from_amount_float,
                to_amount=to_amount_float,
                to_amount_min=to_amount_min,
                fee_usd=total_fee + total_gas,
                estimated_time_seconds=int(estimate.get("executionDuration", 300)),
                tool_name=tool_data.get("name", data.get("tool", "unknown")),
                tx_data=data.get("transactionRequest"),
            )

        except httpx.HTTPStatusError as e:
            logger.warning("bridge.quote_error", status=e.response.status_code, error=str(e))
            return None
        except Exception as e:
            logger.warning("bridge.quote_error", error=str(e))
            return None

    async def check_status(
        self, tx_hash: str, from_chain: str, to_chain: str
    ) -> BridgeStatus:
        """Check bridge transfer status."""
        client = await self._get_client()

        from_config = get_chain_config(from_chain)
        to_config = get_chain_config(to_chain)

        try:
            resp = await client.get(
                f"{LIFI_API_BASE}/status",
                params={
                    "txHash": tx_hash,
                    "fromChain": str(from_config.chain_id),
                    "toChain": str(to_config.chain_id),
                },
            )
            resp.raise_for_status()
            data = resp.json()

            return BridgeStatus(
                status=data.get("status", "UNKNOWN"),
                substatus=data.get("substatus"),
                from_tx=data.get("sending", {}).get("txHash"),
                to_tx=data.get("receiving", {}).get("txHash"),
                bridge_tool=data.get("tool"),
            )

        except Exception as e:
            logger.debug("bridge.status_error", error=str(e))
            return BridgeStatus(status="UNKNOWN")

    async def get_supported_tokens(self, chain: str) -> list[dict]:
        """Get tokens supported for bridging on a chain."""
        client = await self._get_client()
        config = get_chain_config(chain)

        try:
            resp = await client.get(
                f"{LIFI_API_BASE}/tokens",
                params={"chains": str(config.chain_id)},
            )
            resp.raise_for_status()
            data = resp.json()
            tokens = data.get("tokens", {}).get(str(config.chain_id), [])
            return tokens[:50]  # Limit
        except Exception:
            return []

    async def close(self):
        if self._client:
            await self._client.aclose()
            self._client = None
