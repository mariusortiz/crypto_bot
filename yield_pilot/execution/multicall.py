"""Multicall3 — batch multiple on-chain read/write calls into a single RPC call.

Uses Multicall3 (deployed at the same address on all major EVM chains):
  0xcA11bde05977b3631167028862bE2a173976CA11

Reference: https://github.com/mds1/multicall
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import structlog
from web3 import AsyncWeb3
from web3.types import TxReceipt

from yield_pilot.execution.networks import get_web3

logger = structlog.get_logger()

# Multicall3 is deployed at the same address on 70+ chains
MULTICALL3_ADDRESS = "0xcA11bde05977b3631167028862bE2a173976CA11"

MULTICALL3_ABI = [
    {
        "inputs": [
            {
                "components": [
                    {"name": "target", "type": "address"},
                    {"name": "allowFailure", "type": "bool"},
                    {"name": "callData", "type": "bytes"},
                ],
                "name": "calls",
                "type": "tuple[]",
            }
        ],
        "name": "aggregate3",
        "outputs": [
            {
                "components": [
                    {"name": "success", "type": "bool"},
                    {"name": "returnData", "type": "bytes"},
                ],
                "name": "returnData",
                "type": "tuple[]",
            }
        ],
        "stateMutability": "payable",
        "type": "function",
    },
    {
        "inputs": [
            {
                "components": [
                    {"name": "target", "type": "address"},
                    {"name": "allowFailure", "type": "bool"},
                    {"name": "value", "type": "uint256"},
                    {"name": "callData", "type": "bytes"},
                ],
                "name": "calls",
                "type": "tuple[]",
            }
        ],
        "name": "aggregate3Value",
        "outputs": [
            {
                "components": [
                    {"name": "success", "type": "bool"},
                    {"name": "returnData", "type": "bytes"},
                ],
                "name": "returnData",
                "type": "tuple[]",
            }
        ],
        "stateMutability": "payable",
        "type": "function",
    },
]


@dataclass
class Call:
    """A single call to be batched via Multicall3."""
    target: str        # Contract address
    call_data: bytes   # Encoded function call
    allow_failure: bool = True
    value: int = 0     # ETH to send (only for aggregate3Value)

    # For decoding the result
    label: str = ""
    decode_fn: Any = None  # Callable to decode returnData


@dataclass
class CallResult:
    """Result of a single call within a multicall batch."""
    label: str
    success: bool
    raw_data: bytes
    decoded: Any = None
    error: str | None = None


class Multicall:
    """Batch multiple contract calls into a single RPC request.

    Usage:
        mc = Multicall("ethereum")
        mc.add_call(
            target=vault_address,
            call_data=vault_contract.functions.totalAssets().build_transaction(...)["data"],
            label="total_assets",
        )
        mc.add_call(
            target=vault_address,
            call_data=vault_contract.functions.totalSupply().build_transaction(...)["data"],
            label="total_supply",
        )
        results = await mc.execute()
        # results = [CallResult(label="total_assets", ...), CallResult(label="total_supply", ...)]
    """

    def __init__(self, chain: str, max_batch_size: int = 50):
        self.chain = chain
        self.max_batch_size = max_batch_size
        self._calls: list[Call] = []
        self._w3: AsyncWeb3 | None = None

    def add_call(
        self,
        target: str,
        call_data: bytes,
        label: str = "",
        allow_failure: bool = True,
        value: int = 0,
        decode_fn: Any = None,
    ) -> "Multicall":
        """Add a call to the batch. Returns self for chaining."""
        self._calls.append(
            Call(
                target=target,
                call_data=call_data,
                allow_failure=allow_failure,
                value=value,
                label=label or f"call_{len(self._calls)}",
                decode_fn=decode_fn,
            )
        )
        return self

    def add_erc20_balance(
        self,
        token_address: str,
        account: str,
        label: str = "balance",
    ) -> "Multicall":
        """Convenience: add an ERC-20 balanceOf call."""
        from yield_pilot.execution.constants import ERC20_ABI
        w3 = get_web3(self.chain)
        contract = w3.eth.contract(
            address=w3.to_checksum_address(token_address), abi=ERC20_ABI
        )
        call_data = contract.encode_abi("balanceOf", [w3.to_checksum_address(account)])
        self._calls.append(
            Call(
                target=token_address,
                call_data=call_data,
                label=label,
                decode_fn=lambda data: int.from_bytes(data, "big") if data else 0,
            )
        )
        return self

    def add_vault_info(
        self,
        vault_address: str,
        account: str,
        label_prefix: str = "",
    ) -> "Multicall":
        """Convenience: add ERC-4626 vault info calls (totalAssets, totalSupply, balanceOf)."""
        from yield_pilot.execution.constants import ERC4626_ABI
        w3 = get_web3(self.chain)
        vault = w3.eth.contract(
            address=w3.to_checksum_address(vault_address), abi=ERC4626_ABI
        )
        pfx = f"{label_prefix}_" if label_prefix else ""

        for fn_name in ["totalAssets", "totalSupply"]:
            call_data = vault.encode_abi(fn_name, [])
            self._calls.append(
                Call(
                    target=vault_address,
                    call_data=call_data,
                    label=f"{pfx}{fn_name}",
                    decode_fn=lambda data: int.from_bytes(data, "big") if data else 0,
                )
            )

        # balanceOf(account) — shares held
        bal_data = vault.encode_abi("balanceOf", [w3.to_checksum_address(account)])
        self._calls.append(
            Call(
                target=vault_address,
                call_data=bal_data,
                label=f"{pfx}shares",
                decode_fn=lambda data: int.from_bytes(data, "big") if data else 0,
            )
        )
        return self

    async def execute(self) -> list[CallResult]:
        """Execute all batched calls via Multicall3. Splits into chunks if needed."""
        if not self._calls:
            return []

        w3 = get_web3(self.chain)
        multicall = w3.eth.contract(
            address=w3.to_checksum_address(MULTICALL3_ADDRESS), abi=MULTICALL3_ABI
        )

        all_results: list[CallResult] = []

        # Process in batches
        for i in range(0, len(self._calls), self.max_batch_size):
            batch = self._calls[i : i + self.max_batch_size]
            batch_results = await self._execute_batch(w3, multicall, batch)
            all_results.extend(batch_results)

        logger.info(
            "multicall.executed",
            chain=self.chain,
            total_calls=len(self._calls),
            successful=sum(1 for r in all_results if r.success),
        )

        self._calls.clear()
        return all_results

    async def _execute_batch(
        self, w3: AsyncWeb3, multicall, batch: list[Call]
    ) -> list[CallResult]:
        """Execute a single batch of calls."""
        encoded_calls = [
            (
                w3.to_checksum_address(call.target),
                call.allow_failure,
                call.call_data,
            )
            for call in batch
        ]

        try:
            raw_results = await multicall.functions.aggregate3(encoded_calls).call()
        except Exception as e:
            logger.error("multicall.batch_failed", error=str(e), size=len(batch))
            return [
                CallResult(
                    label=call.label,
                    success=False,
                    raw_data=b"",
                    error=str(e),
                )
                for call in batch
            ]

        results = []
        for call, (success, return_data) in zip(batch, raw_results):
            decoded = None
            error = None
            if success and call.decode_fn:
                try:
                    decoded = call.decode_fn(return_data)
                except Exception as e:
                    error = f"Decode error: {e}"
            elif not success:
                error = "Call reverted"

            results.append(
                CallResult(
                    label=call.label,
                    success=success,
                    raw_data=return_data,
                    decoded=decoded,
                    error=error,
                )
            )

        return results

    async def execute_write(
        self,
        sender: str,
        private_key: str,
    ) -> TxReceipt | None:
        """Execute batched write calls as a transaction (aggregate3Value).

        Returns the transaction receipt or None on failure.
        """
        if not self._calls:
            return None

        w3 = get_web3(self.chain)
        multicall = w3.eth.contract(
            address=w3.to_checksum_address(MULTICALL3_ADDRESS), abi=MULTICALL3_ABI
        )

        total_value = sum(c.value for c in self._calls)
        encoded_calls = [
            (
                w3.to_checksum_address(call.target),
                call.allow_failure,
                call.value,
                call.call_data,
            )
            for call in self._calls
        ]

        try:
            tx = await multicall.functions.aggregate3Value(encoded_calls).build_transaction({
                "from": sender,
                "value": total_value,
            })
            signed = w3.eth.account.sign_transaction(tx, private_key)
            tx_hash = await w3.eth.send_raw_transaction(signed.raw_transaction)
            receipt = await w3.eth.wait_for_transaction_receipt(tx_hash, timeout=300)

            logger.info(
                "multicall.write.confirmed",
                tx_hash=tx_hash.hex()[:16],
                gas_used=receipt["gasUsed"],
                calls=len(self._calls),
            )
            self._calls.clear()
            return receipt

        except Exception as e:
            logger.error("multicall.write.failed", error=str(e))
            self._calls.clear()
            return None


async def batch_vault_balances(
    chain: str,
    vault_addresses: list[str],
    account: str,
) -> dict[str, dict[str, int]]:
    """Convenience: fetch totalAssets, totalSupply, and shares for multiple vaults.

    Returns: {vault_address: {"totalAssets": int, "totalSupply": int, "shares": int}}
    """
    mc = Multicall(chain)
    for addr in vault_addresses:
        mc.add_vault_info(addr, account, label_prefix=addr[:10])

    results = await mc.execute()

    data: dict[str, dict[str, int]] = {}
    for addr in vault_addresses:
        pfx = addr[:10]
        info: dict[str, int] = {}
        for r in results:
            if r.label.startswith(pfx) and r.success and r.decoded is not None:
                key = r.label[len(pfx) + 1 :]  # Remove prefix
                info[key] = r.decoded
        data[addr] = info

    return data
