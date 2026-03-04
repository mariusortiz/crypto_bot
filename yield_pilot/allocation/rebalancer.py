"""Rebalancing Decision Engine — decides when and how to rebalance."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import structlog

from yield_pilot.allocation.optimizer import AllocationResult, VaultAllocation
from yield_pilot.config import settings
from yield_pilot.models import Position, PortfolioState, RebalanceOp

logger = structlog.get_logger()


# Estimated costs (USD) — will be refined with real gas data later
GAS_COST_ESTIMATES = {
    "Ethereum": 5.0,
    "Arbitrum": 0.20,
    "Base": 0.05,
    "Optimism": 0.15,
    "Polygon": 0.02,
    "Binance": 0.10,
    "Avalanche": 0.10,
    "Sonic": 0.01,
}
DEFAULT_GAS_COST = 1.0
BRIDGE_COST_ESTIMATE = 3.0  # Average bridge cost USD


@dataclass
class RebalanceDecision:
    """The full rebalancing plan."""

    should_rebalance: bool
    operations: list[RebalanceOp]
    expected_apy_gain: float  # Expected APY improvement
    total_cost_usd: float  # Total cost (gas + slippage + bridge)
    break_even_days: float  # Days to recoup the rebalance cost
    reason: str
    created_at: datetime

    def to_dict(self) -> dict:
        return {
            "should_rebalance": self.should_rebalance,
            "reason": self.reason,
            "expected_apy_gain": round(self.expected_apy_gain, 2),
            "total_cost_usd": round(self.total_cost_usd, 2),
            "break_even_days": round(self.break_even_days, 1),
            "num_operations": len(self.operations),
            "operations": [
                {
                    "from": op.from_vault_id or "wallet",
                    "to": op.to_vault_id or "wallet",
                    "amount_usd": round(op.amount_usd, 2),
                    "gas_usd": round(op.estimated_gas_usd, 2),
                    "reason": op.reason,
                }
                for op in self.operations
            ],
            "created_at": self.created_at.isoformat(),
        }


class RebalanceEngine:
    """Decides if and how to rebalance based on cost-benefit analysis."""

    def evaluate(
        self,
        current_portfolio: PortfolioState,
        target_allocation: AllocationResult,
        deposit_usd: float,
    ) -> RebalanceDecision:
        """Compare current portfolio vs target and decide whether to rebalance."""
        now = datetime.utcnow()

        # If no current positions, it's a fresh deployment
        if not current_portfolio.active_positions:
            ops = self._fresh_deployment(target_allocation, deposit_usd)
            return RebalanceDecision(
                should_rebalance=True,
                operations=ops,
                expected_apy_gain=target_allocation.total_expected_apy,
                total_cost_usd=sum(op.estimated_gas_usd for op in ops),
                break_even_days=0,
                reason="Fresh deployment — no existing positions",
                created_at=now,
            )

        # Compute deltas between current and target
        ops, apy_gain, total_cost = self._compute_rebalance_ops(
            current_portfolio, target_allocation, deposit_usd
        )

        if not ops:
            return RebalanceDecision(
                should_rebalance=False, operations=[], expected_apy_gain=0,
                total_cost_usd=0, break_even_days=0,
                reason="Portfolio already aligned with target",
                created_at=now,
            )

        # Cost-benefit analysis
        # Expected additional yield per day from rebalancing
        daily_yield_gain = (apy_gain / 100) * deposit_usd / 365

        if daily_yield_gain <= 0:
            return RebalanceDecision(
                should_rebalance=False, operations=ops, expected_apy_gain=apy_gain,
                total_cost_usd=total_cost, break_even_days=float("inf"),
                reason="Rebalance would not improve yield",
                created_at=now,
            )

        break_even = total_cost / daily_yield_gain if daily_yield_gain > 0 else float("inf")

        # Dynamic threshold: gain must be 2x the cost, break-even < 10 days
        min_gain_multiplier = 2.0
        max_break_even_days = 10.0

        should_rebalance = (
            apy_gain * deposit_usd / 100 > total_cost * min_gain_multiplier
            and break_even < max_break_even_days
        )

        # Also check daily rebalance limit
        # (In production, this would check actual DB records)

        reason = (
            f"APY gain: +{apy_gain:.2f}%, cost: ${total_cost:.2f}, "
            f"break-even: {break_even:.1f} days"
        )
        if not should_rebalance:
            reason = f"Not worth it — {reason}"

        logger.info(
            "rebalance.evaluated",
            should_rebalance=should_rebalance,
            apy_gain=round(apy_gain, 2),
            cost=round(total_cost, 2),
            break_even=round(break_even, 1),
        )

        return RebalanceDecision(
            should_rebalance=should_rebalance,
            operations=ops,
            expected_apy_gain=apy_gain,
            total_cost_usd=total_cost,
            break_even_days=break_even,
            reason=reason,
            created_at=now,
        )

    def check_degen_exits(
        self, positions: list[Position]
    ) -> list[RebalanceOp]:
        """Check degen positions for take-profit or stop-loss triggers."""
        from yield_pilot.config import settings as s
        degen_cfg = s.degen
        ops = []

        for pos in positions:
            if not pos.is_degen or pos.status != "active":
                continue

            pnl_pct = pos.pnl_pct

            # Take profit level 1: +100%
            if pnl_pct >= 1.0 and not pos.tp1_triggered:
                exit_amount = pos.current_usd * degen_cfg.take_profit_2x
                ops.append(RebalanceOp(
                    from_vault_id=pos.vault_id,
                    to_vault_id=None,  # Back to wallet
                    amount_usd=exit_amount,
                    from_chain=pos.chain,
                    reason=f"TP1: +{pnl_pct*100:.0f}% — securing {degen_cfg.take_profit_2x*100:.0f}%",
                ))

            # Take profit level 2: +400%
            elif pnl_pct >= 4.0 and not pos.tp2_triggered:
                exit_amount = pos.current_usd * degen_cfg.take_profit_5x
                ops.append(RebalanceOp(
                    from_vault_id=pos.vault_id,
                    to_vault_id=None,
                    amount_usd=exit_amount,
                    from_chain=pos.chain,
                    reason=f"TP2: +{pnl_pct*100:.0f}% — securing {degen_cfg.take_profit_5x*100:.0f}%",
                ))

            # Stop loss: -40%
            elif pnl_pct <= -degen_cfg.stop_loss_pct:
                ops.append(RebalanceOp(
                    from_vault_id=pos.vault_id,
                    to_vault_id=None,
                    amount_usd=pos.current_usd,
                    from_chain=pos.chain,
                    reason=f"STOP LOSS: {pnl_pct*100:.0f}% — cutting losses",
                ))

            # Max hold time exceeded
            elif pos.hold_days > degen_cfg.max_hold_days:
                ops.append(RebalanceOp(
                    from_vault_id=pos.vault_id,
                    to_vault_id=None,
                    amount_usd=pos.current_usd,
                    from_chain=pos.chain,
                    reason=f"MAX HOLD: {pos.hold_days:.0f} days — rotating out",
                ))

        return ops

    # ── Internal ─────────────────────────────────────────────────

    def _fresh_deployment(
        self, target: AllocationResult, deposit_usd: float
    ) -> list[RebalanceOp]:
        """Generate ops for initial deployment into vaults."""
        ops = []
        for alloc in target.allocations:
            gas = self._estimate_gas(alloc.chain)
            ops.append(RebalanceOp(
                from_vault_id=None,
                to_vault_id=alloc.vault_id,
                amount_usd=alloc.amount_usd,
                to_chain=alloc.chain,
                estimated_gas_usd=gas,
                reason=f"Initial deposit — {alloc.weight*100:.0f}% allocation",
            ))
        return ops

    def _compute_rebalance_ops(
        self,
        current: PortfolioState,
        target: AllocationResult,
        deposit_usd: float,
    ) -> tuple[list[RebalanceOp], float, float]:
        """Compute delta operations, APY gain, and total cost."""
        current_map: dict[str, Position] = {p.vault_id: p for p in current.active_positions}
        target_map: dict[str, VaultAllocation] = {a.vault_id: a for a in target.allocations}

        ops = []
        total_cost = 0.0

        # Vaults to exit (in current but not in target, or over-allocated)
        for vault_id, pos in current_map.items():
            target_alloc = target_map.get(vault_id)
            if not target_alloc:
                # Full exit
                gas = self._estimate_gas(pos.chain)
                ops.append(RebalanceOp(
                    from_vault_id=vault_id,
                    to_vault_id=None,
                    amount_usd=pos.current_usd,
                    from_chain=pos.chain,
                    estimated_gas_usd=gas,
                    reason="Exiting — no longer in optimal allocation",
                ))
                total_cost += gas
            elif pos.allocation_pct > target_alloc.weight * 100 + 5:  # >5% over-allocated
                excess = pos.current_usd - target_alloc.amount_usd
                if excess > 10:  # Worth moving
                    gas = self._estimate_gas(pos.chain)
                    ops.append(RebalanceOp(
                        from_vault_id=vault_id,
                        to_vault_id=None,
                        amount_usd=excess,
                        from_chain=pos.chain,
                        estimated_gas_usd=gas,
                        reason=f"Reducing allocation by ${excess:.0f}",
                    ))
                    total_cost += gas

        # Vaults to enter (in target but not in current, or under-allocated)
        for vault_id, alloc in target_map.items():
            current_pos = current_map.get(vault_id)
            if not current_pos:
                gas = self._estimate_gas(alloc.chain)
                bridge_cost = 0.0
                # Check if cross-chain (need bridge)
                current_chains = {p.chain for p in current.active_positions}
                if alloc.chain not in current_chains and current_chains:
                    bridge_cost = BRIDGE_COST_ESTIMATE
                ops.append(RebalanceOp(
                    from_vault_id=None,
                    to_vault_id=vault_id,
                    amount_usd=alloc.amount_usd,
                    to_chain=alloc.chain,
                    estimated_gas_usd=gas,
                    estimated_bridge_cost_usd=bridge_cost,
                    reason=f"New position — {alloc.weight*100:.0f}% allocation",
                ))
                total_cost += gas + bridge_cost

        # APY gain estimate
        current_apy = current.weighted_apy
        target_apy = target.total_expected_apy
        apy_gain = target_apy - current_apy

        return ops, apy_gain, total_cost

    @staticmethod
    def _estimate_gas(chain: str) -> float:
        """Estimate gas cost for a transaction on a given chain."""
        return GAS_COST_ESTIMATES.get(chain, DEFAULT_GAS_COST)
