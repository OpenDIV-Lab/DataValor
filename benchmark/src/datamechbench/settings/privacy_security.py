"""Threat-model-aligned privacy and security benchmark settings."""

from __future__ import annotations

from decimal import Decimal

import numpy as np

from ..models import ProcurementCase, ProcurementInput, ValuationCase


def make_deletion_risk_cases() -> tuple[ValuationCase, ...]:
    """Finite deletion games matching the DeRDaVa independent-stay model."""

    owners = ("a", "b", "c", "d")
    weights = {"a": 1.0, "b": 2.0, "c": 3.0, "d": 5.0}
    regimes = {
        "balanced": {"a": 0.80, "b": 0.80, "c": 0.80, "d": 0.80},
        "high_value_fragile": {"a": 0.95, "b": 0.85, "c": 0.65, "d": 0.45},
        "low_value_fragile": {"a": 0.45, "b": 0.65, "c": 0.85, "d": 0.95},
    }
    alpha = 0.25
    cases = []
    for regime, stay in regimes.items():
        for replicate, synergy in enumerate((0.0, 3.0)):
            def utility(coalition, synergy=synergy):
                members = set(coalition)
                return sum(weights[item] for item in members) + (
                    synergy if {"c", "d"}.issubset(members) else 0.0
                )

            cases.append(
                ValuationCase(
                    case_id=f"VDEL-{regime}-r{replicate}",
                    owner_ids=owners,
                    utility=utility,
                    case_type="deletion_risk",
                    metadata={
                        "benchmark_setting": "V-DELETION-RISK",
                        "threat_model_id": "stochastic-owner-deletion",
                        "protected_object": "post-deletion data value",
                        "source_id": "derdava",
                        "independent_block": f"deletion-{regime}-{replicate}",
                        "regime": regime,
                        "stay_probabilities": stay,
                        "deletion_tail_alpha": alpha,
                        "deletion_selection_k": 2,
                        "assumptions": (
                            "independent_bernoulli_owner_stay_events",
                            "known_stay_probabilities",
                            "finite_coalition_game",
                        ),
                        "pilot": False,
                    },
                )
            )
    return tuple(cases)


def make_privacy_procurement_cases(seed: int = 42) -> tuple[ProcurementCase, ...]:
    """Privacy-auction cases spanning the correlation models used in the papers."""

    sellers = tuple(f"p{index}" for index in range(8))
    cases = []
    for correlation in ("negative", "independent", "positive"):
        for contract in ("fixed_budget", "fixed_accuracy"):
            for replicate in range(2):
                # Keep private bits, base costs, and privacy requirements fixed
                # across correlation regimes so only the cost/data relation changes.
                rng = np.random.default_rng(seed + 10 * replicate)
                bits = {seller: int(value) for seller, value in zip(sellers, rng.integers(0, 2, len(sellers)))}
                base = rng.uniform(0.15, 0.85, len(sellers))
                if correlation == "positive":
                    assignment = sorted(sellers, key=lambda seller: (bits[seller], seller))
                elif correlation == "negative":
                    assignment = sorted(sellers, key=lambda seller: (-bits[seller], seller))
                else:
                    assignment = list(sellers)
                assigned_costs = dict(zip(assignment, sorted(base)))
                costs = {
                    seller: Decimal(f"{assigned_costs[seller]:.6f}")
                    for seller in sellers
                }
                privacy_requirements = {
                    seller: float(0.5 + 1.5 * rng.random()) for seller in sellers
                }
                variance_menus = {
                    seller: (
                        {"variance": 1.0, "cost": float(costs[seller]) * 0.5},
                        {"variance": 0.25, "cost": float(costs[seller])},
                    )
                    for seller in sellers
                }
                budget = Decimal("5.5") if contract == "fixed_budget" else Decimal("20")

                def utility(selected, privacy_requirements=privacy_requirements):
                    return sum(privacy_requirements[seller] for seller in set(selected))

                public_metadata = {
                    "private_bits": bits,
                    "privacy_requirements": privacy_requirements,
                    "target_accuracy": 0.30,
                    "variance_target": 0.12,
                    "variance_menus": variance_menus,
                    "contract": contract,
                    "cost_data_correlation": correlation,
                }
                public = ProcurementInput(
                    seller_ids=sellers,
                    reported_costs=costs,
                    budget=budget,
                    utility=utility,
                    seller_values=privacy_requirements,
                    metadata=public_metadata,
                )
                cases.append(
                    ProcurementCase(
                        case_id=f"PPRIV-{correlation}-{contract}-r{replicate}",
                        public=public,
                        true_costs=costs,
                        case_type="privacy_procurement",
                        metadata={
                            "benchmark_setting": (
                                "P-PRIVACY-BUDGET"
                                if contract == "fixed_budget"
                                else "P-PRIVACY-ACCURACY"
                            ),
                            "threat_model_id": "strategic-private-privacy-cost",
                            "protected_object": "private bits and privacy valuations",
                            "source_id": "privacy_procurement_literature",
                            "independent_block": f"privacy-{contract}-{replicate}",
                            "cost_data_correlation": correlation,
                            "contract": contract,
                            "assumptions": (
                                "single_parameter_privacy_costs",
                                "binary_private_statistic",
                                "declared_privacy_loss_contract",
                            ),
                            "pilot": False,
                        },
                    )
                )
    return tuple(cases)


__all__ = ["make_deletion_risk_cases", "make_privacy_procurement_cases"]
