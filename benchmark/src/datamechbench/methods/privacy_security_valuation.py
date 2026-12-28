"""Paper-specialized privacy and security valuation mechanisms.

The implementations intentionally target finite cooperative games so the
mechanism, rather than an approximation backend, is what the benchmark tests.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Mapping
from typing import Any

import numpy as np

from ..models import ValuationCase, ValuationOutput


def _subsets(players: tuple[str, ...]):
    for size in range(len(players) + 1):
        yield from itertools.combinations(players, size)


class _Utility:
    def __init__(self, fn: Callable[[tuple[str, ...]], float]) -> None:
        self.fn = fn
        self.cache: dict[tuple[str, ...], float] = {}

    def __call__(self, coalition) -> float:
        key = tuple(sorted(set(coalition)))
        if key not in self.cache:
            self.cache[key] = float(self.fn(key))
        return self.cache[key]


def _semivalue(
    players: tuple[str, ...],
    utility: _Utility,
    family: str,
    params: Mapping[str, Any],
) -> dict[str, float]:
    n = len(players)
    inclusion = float(params.get("inclusion_probability", 0.5))
    alpha = float(params.get("alpha", 4.0))
    beta = float(params.get("beta", 1.0))
    if not 0.0 <= inclusion <= 1.0:
        raise ValueError("inclusion_probability must be in [0, 1]")
    if alpha <= 0 or beta <= 0:
        raise ValueError("beta-semivalue parameters must be positive")
    beta_normalizer = math.gamma(alpha) * math.gamma(beta) / math.gamma(alpha + beta)
    scores: dict[str, float] = {}
    for owner in players:
        others = tuple(item for item in players if item != owner)
        score = 0.0
        for subset in _subsets(others):
            size = len(subset)
            if family == "shapley":
                weight = 1.0 / (n * math.comb(n - 1, size))
            elif family == "banzhaf":
                weight = 1.0 / (2 ** max(0, n - 1))
            elif family == "weighted_banzhaf":
                weight = inclusion**size * (1.0 - inclusion) ** (n - 1 - size)
            elif family == "beta":
                weight = (
                    math.gamma(size + alpha)
                    * math.gamma(n - 1 - size + beta)
                    / math.gamma(n - 1 + alpha + beta)
                    / beta_normalizer
                )
            else:
                raise KeyError(f"unknown semivalue family: {family}")
            score += weight * (utility((*subset, owner)) - utility(subset))
        scores[owner] = round(float(score), 12)
    return scores


def _weighted_banzhaf(
    case: ValuationCase, params: Mapping[str, Any]
) -> ValuationOutput:
    utility = _Utility(case.utility)
    scores = _semivalue(case.owner_ids, utility, "weighted_banzhaf", params)
    return ValuationOutput(
        scores,
        diagnostics={
            "paper_algorithm": "Weighted Banzhaf exact semivalue",
            "inclusion_probability": float(params.get("inclusion_probability", 0.5)),
        },
        utility_calls=len(utility.cache),
    )


def _survival_distribution(
    players: tuple[str, ...], probabilities: Mapping[str, float]
) -> tuple[tuple[tuple[str, ...], float], ...]:
    distribution = []
    for survivors in _subsets(players):
        survivor_set = set(survivors)
        probability = 1.0
        for owner in players:
            p = float(probabilities[owner])
            if not 0.0 <= p <= 1.0:
                raise ValueError("stay probabilities must be in [0, 1]")
            probability *= p if owner in survivor_set else 1.0 - p
        distribution.append((survivors, probability))
    return tuple(distribution)


def _lower_tail_cvar(outcomes: list[tuple[float, float]], alpha: float) -> float:
    if not 0.0 < alpha <= 1.0:
        raise ValueError("risk_alpha must be in (0, 1]")
    remaining = alpha
    total = 0.0
    for value, probability in sorted(outcomes):
        mass = min(remaining, probability)
        total += mass * value
        remaining -= mass
        if remaining <= 1e-15:
            break
    return total / alpha


def _derdava(
    case: ValuationCase,
    params: Mapping[str, Any],
    family: str,
    *,
    risk: bool,
) -> ValuationOutput:
    probabilities = case.metadata.get("stay_probabilities")
    if not isinstance(probabilities, Mapping) or set(probabilities) != set(case.owner_ids):
        raise ValueError("DeRDaVa requires stay_probabilities for every owner")
    distribution = _survival_distribution(case.owner_ids, probabilities)
    base_utility = _Utility(case.utility)
    if risk:
        risk_alpha = float(params.get("risk_alpha", 0.25))

        def transformed(coalition: tuple[str, ...]) -> float:
            members = set(coalition)
            outcomes = [
                (
                    base_utility(tuple(owner for owner in survivors if owner in members)),
                    probability,
                )
                for survivors, probability in distribution
                if probability > 0.0
            ]
            return _lower_tail_cvar(outcomes, risk_alpha)

        risk_utility = _Utility(transformed)
        scores = _semivalue(case.owner_ids, risk_utility, family, params)
        calls = len(base_utility.cache)
    else:
        # Equation 8: expected NPO semivalue over realized staying sets.
        scores = {owner: 0.0 for owner in case.owner_ids}
        calls = 0
        for survivors, probability in distribution:
            if probability == 0.0 or not survivors:
                continue
            local_utility = _Utility(case.utility)
            local_scores = _semivalue(survivors, local_utility, family, params)
            calls += len(local_utility.cache)
            for owner, value in local_scores.items():
                scores[owner] += probability * value
        scores = {owner: round(value, 12) for owner, value in scores.items()}
        risk_alpha = 1.0
    return ValuationOutput(
        scores,
        diagnostics={
            "paper_algorithm": "Risk-DeRDaVa" if risk else "DeRDaVa Equation 8",
            "base_semivalue": family,
            "deletion_model": "independent_bernoulli",
            "risk_alpha": risk_alpha,
            "survival_states": len(distribution),
        },
        utility_calls=calls,
    )


def _layered_dp_shapley(
    case: ValuationCase, params: Mapping[str, Any], seed: int
) -> ValuationOutput:
    epsilon = float(params.get("epsilon", 1.0))
    delta = float(params.get("delta", 0.0))
    sensitivity = float(params.get("sensitivity", 1.0))
    if epsilon <= 0 or delta < 0 or sensitivity <= 0:
        raise ValueError("invalid private Layered Shapley parameters")
    utility = _Utility(case.utility)
    exact = _semivalue(case.owner_ids, utility, "shapley", params)
    rng = np.random.default_rng(seed)
    scale = sensitivity / epsilon
    scores = {
        owner: float(value + rng.laplace(0.0, scale)) for owner, value in exact.items()
    }
    return ValuationOutput(
        scores,
        diagnostics={
            "paper_algorithm": "Layered Shapley external-noise core",
            "layer_estimator": "exact finite-layer means",
            "requested_epsilon": epsilon,
            "requested_delta": delta,
            "privacy_accountant": "unverified_external_sensitivity",
            "laplace_scale": scale,
        },
        utility_calls=len(utility.cache),
    )


def evaluate_privacy_security_valuation(
    method_id: str,
    case: ValuationCase,
    params: Mapping[str, Any],
    seed: int,
) -> ValuationOutput:
    if method_id == "weighted_banzhaf":
        return _weighted_banzhaf(case, params)
    if method_id == "layered_dp_shapley":
        return _layered_dp_shapley(case, params, seed)
    risk = method_id.startswith("risk_derdava_")
    if method_id.startswith("derdava_") or risk:
        family = method_id.rsplit("_", 1)[-1]
        return _derdava(case, params, family, risk=risk)
    raise KeyError(f"unknown privacy/security valuation method: {method_id}")


__all__ = ["evaluate_privacy_security_valuation"]
