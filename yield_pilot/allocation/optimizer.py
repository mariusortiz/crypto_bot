"""Allocation Engine — portfolio optimizer using Modified Mean-Variance."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
from scipy.optimize import minimize
import structlog

from yield_pilot.config import (
    PROFILE_CONSTRAINTS,
    RiskProfile,
    settings,
)
from yield_pilot.models import VaultScore, VaultSnapshot

logger = structlog.get_logger()


@dataclass
class AllocationResult:
    """Optimal allocation for a portfolio."""

    allocations: list[VaultAllocation]
    profile: str
    total_expected_apy: float
    portfolio_risk: float
    diversification_score: float  # 0-1, higher = more diversified
    computed_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def total_allocation_pct(self) -> float:
        return sum(a.weight for a in self.allocations)

    def to_dict(self) -> dict:
        return {
            "profile": self.profile,
            "total_expected_apy": round(self.total_expected_apy, 2),
            "portfolio_risk": round(self.portfolio_risk, 4),
            "diversification_score": round(self.diversification_score, 2),
            "num_vaults": len(self.allocations),
            "allocations": [a.to_dict() for a in self.allocations],
            "computed_at": self.computed_at.isoformat(),
        }


@dataclass
class VaultAllocation:
    """A single vault allocation within the portfolio."""

    vault_id: str
    vault_name: str
    chain: str
    protocol: str
    symbol: str
    weight: float  # 0.0-1.0 (portfolio percentage)
    amount_usd: float
    expected_apy: float
    risk_score: float
    is_stablecoin: bool
    is_degen: bool = False
    reason: str = ""

    def to_dict(self) -> dict:
        return {
            "vault_id": self.vault_id,
            "vault_name": self.vault_name,
            "chain": self.chain,
            "protocol": self.protocol,
            "symbol": self.symbol,
            "weight_pct": round(self.weight * 100, 1),
            "amount_usd": round(self.amount_usd, 2),
            "expected_apy": round(self.expected_apy, 2),
            "risk_score": round(self.risk_score, 1),
            "is_stablecoin": self.is_stablecoin,
            "is_degen": self.is_degen,
            "reason": self.reason,
        }


class AllocationEngine:
    """Optimizes portfolio allocation across vaults."""

    def optimize(
        self,
        vaults: list[VaultSnapshot],
        scores: list[VaultScore],
        profile: RiskProfile,
        deposit_usd: float,
    ) -> AllocationResult:
        """Compute optimal allocation for a given profile and deposit amount."""
        constraints = PROFILE_CONSTRAINTS[profile]

        # Pre-filter vaults based on profile constraints
        candidates = self._filter_candidates(vaults, scores, constraints, profile)

        if not candidates:
            logger.warning("allocation.no_candidates", profile=profile.value)
            return AllocationResult(
                allocations=[], profile=profile.value,
                total_expected_apy=0, portfolio_risk=0, diversification_score=0,
            )

        if profile == RiskProfile.DEGEN:
            return self._optimize_degen(candidates, constraints, deposit_usd)

        return self._optimize_standard(candidates, constraints, deposit_usd, profile)

    def _optimize_standard(
        self,
        candidates: list[_Candidate],
        constraints,
        deposit_usd: float,
        profile: RiskProfile,
    ) -> AllocationResult:
        """Standard Mean-Variance optimization for conservative/balanced/aggressive."""
        n = len(candidates)
        if n == 0:
            return AllocationResult(
                allocations=[], profile=profile.value,
                total_expected_apy=0, portfolio_risk=0, diversification_score=0,
            )

        # Expected yields (adjusted for sustainability)
        expected_yields = np.array([c.expected_yield for c in candidates])

        # Risk (volatility proxy from sigma, or inverse of risk_score)
        risks = np.array([c.risk for c in candidates])

        # Build covariance matrix (simplified: diagonal + chain/protocol correlation)
        cov_matrix = self._build_covariance(candidates, risks)

        lambda_ = constraints.risk_aversion

        # Optimization: maximize yield - lambda * risk
        def objective(weights):
            portfolio_yield = weights @ expected_yields
            portfolio_risk = weights @ cov_matrix @ weights
            return -(portfolio_yield - lambda_ * portfolio_risk)

        # Constraints
        opt_constraints = [
            {"type": "eq", "fun": lambda w: np.sum(w) - 1.0},  # Fully invested
        ]

        # Bounds per vault
        bounds = [(0, constraints.max_allocation_per_vault) for _ in range(n)]

        # Chain concentration constraints
        chain_groups = self._group_by(candidates, "chain")
        for chain_indices in chain_groups.values():
            opt_constraints.append({
                "type": "ineq",
                "fun": lambda w, idx=chain_indices: constraints.max_chain_pct - sum(w[i] for i in idx),
            })

        # Protocol concentration constraints
        proto_groups = self._group_by(candidates, "protocol")
        for proto_indices in proto_groups.values():
            opt_constraints.append({
                "type": "ineq",
                "fun": lambda w, idx=proto_indices: constraints.max_protocol_pct - sum(w[i] for i in idx),
            })

        # Stablecoin minimum
        if constraints.stablecoin_min_pct > 0:
            stable_indices = [i for i, c in enumerate(candidates) if c.vault.is_stablecoin]
            if stable_indices:
                opt_constraints.append({
                    "type": "ineq",
                    "fun": lambda w, idx=stable_indices: sum(w[i] for i in idx) - constraints.stablecoin_min_pct,
                })

        # Initial guess: equal weight
        w0 = np.full(n, 1.0 / n)

        # Optimize
        result = minimize(
            objective, w0, method="SLSQP",
            bounds=bounds, constraints=opt_constraints,
            options={"maxiter": 500, "ftol": 1e-10},
        )

        if not result.success:
            logger.warning("allocation.optimization_failed", message=result.message)
            # Fallback: equal-weight top vaults
            weights = np.zeros(n)
            k = min(constraints.max_vaults, n)
            weights[:k] = 1.0 / k
        else:
            weights = result.x

        # Filter out tiny allocations and enforce min_vaults
        weights = self._clean_weights(weights, constraints)

        # Build allocations
        allocations = self._build_allocations(candidates, weights, deposit_usd)

        total_apy = sum(a.weight * a.expected_apy for a in allocations)
        port_risk = float(weights @ cov_matrix @ weights) if len(weights) == len(candidates) else 0.0
        div_score = self._diversification_score(allocations)

        logger.info(
            "allocation.optimized",
            profile=profile.value,
            vaults=len(allocations),
            expected_apy=round(total_apy, 2),
            risk=round(port_risk, 4),
        )

        return AllocationResult(
            allocations=allocations,
            profile=profile.value,
            total_expected_apy=total_apy,
            portfolio_risk=port_risk,
            diversification_score=div_score,
        )

    def _optimize_degen(
        self,
        candidates: list[_Candidate],
        constraints,
        deposit_usd: float,
    ) -> AllocationResult:
        """Degen mode: split between safe core and degen bucket (Buckshot strategy)."""
        from yield_pilot.config import settings as s

        degen_cfg = s.degen
        core_usd = deposit_usd * degen_cfg.core_safe_pct
        degen_usd = deposit_usd * degen_cfg.degen_bucket_pct

        # Split candidates into safe and degen
        safe_candidates = [c for c in candidates if not c.is_degen_candidate]
        degen_candidates = [c for c in candidates if c.is_degen_candidate]

        allocations: list[VaultAllocation] = []

        # === SAFE CORE (40%) ===
        # Top safe vaults by composite score, equal-ish weight
        safe_candidates.sort(key=lambda c: c.composite_score, reverse=True)
        n_safe = min(4, len(safe_candidates))
        if n_safe > 0:
            safe_weight_each = degen_cfg.core_safe_pct / n_safe
            for c in safe_candidates[:n_safe]:
                allocations.append(VaultAllocation(
                    vault_id=c.vault.vault_id,
                    vault_name=c.vault.name,
                    chain=c.vault.chain,
                    protocol=c.vault.protocol,
                    symbol=c.vault.symbol,
                    weight=safe_weight_each,
                    amount_usd=safe_weight_each * deposit_usd,
                    expected_apy=c.expected_yield,
                    risk_score=c.risk_score,
                    is_stablecoin=c.vault.is_stablecoin,
                    is_degen=False,
                    reason="Safe core position",
                ))

        # === DEGEN BUCKET (60%) ===
        # Spread across many small positions
        degen_candidates.sort(key=lambda c: c.composite_score, reverse=True)
        max_per_vault = degen_cfg.max_per_vault_pct
        n_degen = min(degen_cfg.max_vaults_degen, len(degen_candidates))
        n_degen = max(n_degen, min(degen_cfg.min_vaults_degen, len(degen_candidates)))

        if n_degen > 0:
            # Weight by composite score but cap each position
            degen_top = degen_candidates[:n_degen]
            raw_scores = np.array([c.composite_score for c in degen_top])
            raw_weights = raw_scores / raw_scores.sum() * degen_cfg.degen_bucket_pct

            # Cap individual positions
            raw_weights = np.minimum(raw_weights, max_per_vault)
            # Renormalize to fill the degen bucket
            if raw_weights.sum() > 0:
                raw_weights = raw_weights / raw_weights.sum() * degen_cfg.degen_bucket_pct

            for i, c in enumerate(degen_top):
                w = float(raw_weights[i])
                if w < 0.01:  # Skip < 1% allocations
                    continue
                allocations.append(VaultAllocation(
                    vault_id=c.vault.vault_id,
                    vault_name=c.vault.name,
                    chain=c.vault.chain,
                    protocol=c.vault.protocol,
                    symbol=c.vault.symbol,
                    weight=w,
                    amount_usd=w * deposit_usd,
                    expected_apy=c.expected_yield,
                    risk_score=c.risk_score,
                    is_stablecoin=c.vault.is_stablecoin,
                    is_degen=True,
                    reason=f"Degen hunt — APY {c.vault.apy_total:.0f}%",
                ))

        total_apy = sum(a.weight * a.expected_apy for a in allocations)
        div_score = self._diversification_score(allocations)

        logger.info(
            "allocation.degen_optimized",
            safe_positions=sum(1 for a in allocations if not a.is_degen),
            degen_positions=sum(1 for a in allocations if a.is_degen),
            expected_apy=round(total_apy, 2),
        )

        return AllocationResult(
            allocations=allocations,
            profile="degen",
            total_expected_apy=total_apy,
            portfolio_risk=0.0,  # Risk model doesn't apply well to degen
            diversification_score=div_score,
        )

    # ── Helpers ──────────────────────────────────────────────────

    def _filter_candidates(
        self,
        vaults: list[VaultSnapshot],
        scores: list[VaultScore],
        constraints,
        profile: RiskProfile,
    ) -> list[_Candidate]:
        """Filter and enrich vaults for optimization."""
        score_map = {s.vault_id: s for s in scores}

        candidates = []
        for vault in vaults:
            score = score_map.get(vault.vault_id)
            if not score:
                continue

            # Apply profile-specific TVL filter
            if vault.tvl_usd < constraints.min_tvl:
                continue

            # Apply risk floor
            if score.risk_score < constraints.min_risk_score:
                continue

            # Expected yield with mean-reversion decay
            expected = self._estimate_expected_yield(vault)

            # Risk proxy
            sigma = vault.sigma if vault.sigma and vault.sigma > 0 else vault.apy_total * 0.3
            risk = sigma / max(vault.apy_total, 0.1)  # Normalized risk

            # Degen classification
            is_degen = vault.apy_total >= 50 and vault.tvl_usd < 10_000_000

            candidates.append(_Candidate(
                vault=vault,
                score=score,
                expected_yield=expected,
                risk=risk,
                risk_score=score.risk_score,
                composite_score=score.composite_score,
                is_degen_candidate=is_degen,
            ))

        # Sort by composite score, take top N to keep optimization tractable
        candidates.sort(key=lambda c: c.composite_score, reverse=True)
        max_candidates = constraints.max_vaults * 5  # Consider 5x more than max for optimization
        return candidates[:max(max_candidates, 30)]

    def _estimate_expected_yield(self, vault: VaultSnapshot) -> float:
        """Estimate forward-looking yield with mean-reversion adjustment."""
        apy = vault.apy_total

        if vault.mu and vault.mu > 0:
            # Mean-reversion: pull extreme APYs toward the mean
            deviation = (apy - vault.mu) / max(vault.mu, 0.01)
            # Decay factor: high deviations get pulled back more
            decay = max(0.3, 1.0 - abs(deviation) * 0.2)
            expected = apy * decay + vault.mu * (1 - decay)
        else:
            # No mean data: apply conservative decay for high APYs
            if apy > 100:
                expected = apy * 0.4  # High APY likely unsustainable
            elif apy > 50:
                expected = apy * 0.6
            elif apy > 20:
                expected = apy * 0.8
            else:
                expected = apy * 0.9

        # Reward-heavy vaults are less sustainable
        if vault.apy_reward and vault.apy_total > 0:
            reward_pct = vault.apy_reward / vault.apy_total
            if reward_pct > 0.8:
                expected *= 0.7  # 80%+ from rewards = fragile
            elif reward_pct > 0.5:
                expected *= 0.85

        return max(0, expected)

    def _build_covariance(
        self, candidates: list[_Candidate], risks: np.ndarray
    ) -> np.ndarray:
        """Build simplified covariance matrix."""
        n = len(candidates)
        # Diagonal: individual variance
        cov = np.diag(risks ** 2)

        # Add correlation for same-chain vaults (0.3 correlation)
        # and same-protocol vaults (0.5 correlation)
        for i in range(n):
            for j in range(i + 1, n):
                corr = 0.0
                if candidates[i].vault.chain == candidates[j].vault.chain:
                    corr += 0.2
                if candidates[i].vault.protocol == candidates[j].vault.protocol:
                    corr += 0.3
                if corr > 0:
                    cov[i, j] = corr * risks[i] * risks[j]
                    cov[j, i] = cov[i, j]

        return cov

    def _clean_weights(self, weights: np.ndarray, constraints) -> np.ndarray:
        """Remove tiny allocations and enforce min/max vault count."""
        # Zero out allocations < 2%
        weights[weights < 0.02] = 0

        # Count active vaults
        active = np.sum(weights > 0)

        # If too few, add more
        if active < constraints.min_vaults:
            # Find inactive vaults and activate them with minimum weight
            inactive = np.where(weights == 0)[0]
            needed = constraints.min_vaults - int(active)
            for idx in inactive[:needed]:
                weights[idx] = 0.05  # 5% minimum

        # If too many, remove smallest
        if active > constraints.max_vaults:
            sorted_indices = np.argsort(weights)
            excess = int(active) - constraints.max_vaults
            for idx in sorted_indices[:excess]:
                if weights[idx] > 0:
                    weights[idx] = 0

        # Renormalize to sum to 1
        total = weights.sum()
        if total > 0:
            weights = weights / total

        return weights

    def _build_allocations(
        self,
        candidates: list[_Candidate],
        weights: np.ndarray,
        deposit_usd: float,
    ) -> list[VaultAllocation]:
        """Convert weights to VaultAllocation objects."""
        allocations = []
        for i, c in enumerate(candidates):
            w = float(weights[i]) if i < len(weights) else 0.0
            if w < 0.01:
                continue
            allocations.append(VaultAllocation(
                vault_id=c.vault.vault_id,
                vault_name=c.vault.name,
                chain=c.vault.chain,
                protocol=c.vault.protocol,
                symbol=c.vault.symbol,
                weight=w,
                amount_usd=w * deposit_usd,
                expected_apy=c.expected_yield,
                risk_score=c.risk_score,
                is_stablecoin=c.vault.is_stablecoin,
            ))

        allocations.sort(key=lambda a: a.weight, reverse=True)
        return allocations

    @staticmethod
    def _group_by(candidates: list[_Candidate], attr: str) -> dict[str, list[int]]:
        """Group candidate indices by a vault attribute."""
        groups: dict[str, list[int]] = {}
        for i, c in enumerate(candidates):
            key = getattr(c.vault, attr)
            groups.setdefault(key, []).append(i)
        return groups

    @staticmethod
    def _diversification_score(allocations: list[VaultAllocation]) -> float:
        """Herfindahl-Hirschman Index inverted: 1 = perfectly diversified."""
        if not allocations:
            return 0.0
        weights = [a.weight for a in allocations]
        hhi = sum(w ** 2 for w in weights)
        n = len(allocations)
        if n <= 1:
            return 0.0
        # Normalize: HHI ranges from 1/n (equal) to 1 (concentrated)
        min_hhi = 1.0 / n
        return max(0, 1.0 - (hhi - min_hhi) / (1.0 - min_hhi))


@dataclass
class _Candidate:
    """Internal optimization candidate."""

    vault: VaultSnapshot
    score: VaultScore
    expected_yield: float
    risk: float
    risk_score: float
    composite_score: float
    is_degen_candidate: bool
