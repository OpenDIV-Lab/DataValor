"""Paper-specialized mechanisms for procurement of privacy-sensitive data."""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Mapping

import numpy as np

from ..models import AllocationRecord, MarketOutcome, MethodSpec, PaymentRecord, ProcurementInput
from ..registry import MethodRegistry


def _spec(
    method_id: str,
    source: str,
    reference_key: str,
    algorithm_location: str,
    *,
    stochastic: bool = False,
    deviations: tuple[str, ...] = (),
    truthful: bool = False,
    setting: str,
) -> MethodSpec:
    return MethodSpec(
        method_id=method_id,
        family_id=method_id,
        track="procurement",
        role="method",
        source=source,
        version="1.0",
        stochastic=stochastic,
        capabilities=frozenset(
            {"allocations", "payments", "privacy_contract"}
            | ({"truthful_payments", "strategic_reports"} if truthful else set())
        ),
        assumptions=("binary_private_statistic", "single_parameter_privacy_costs"),
        supported_case_types=frozenset({"privacy_procurement"}),
        supported_settings=frozenset({setting}),
        provenance_kind="paper_variant" if deviations else "paper_exact",
        reference_keys=(reference_key,),
        algorithm_location=algorithm_location,
        deviations=deviations,
    )


def _outcome(
    selected: tuple[str, ...],
    payments: Mapping[str, Decimal],
    diagnostics: Mapping[str, Any],
) -> MarketOutcome:
    return MarketOutcome(
        selected_ids=selected,
        allocations=tuple(AllocationRecord(seller, "buyer", (seller,)) for seller in selected),
        payments=tuple(
            PaymentRecord("buyer", seller, payments[seller], "privacy_procurement", (seller,))
            for seller in selected
        ),
        diagnostics=diagnostics,
    )


def _query_diagnostics(
    case: ProcurementInput,
    selected: tuple[str, ...],
    estimate: float,
    purchased_privacy: float,
    paper_algorithm: str,
    **extra: Any,
) -> dict[str, Any]:
    bits = case.metadata["private_bits"]
    truth = float(sum(int(bits[seller]) for seller in case.seller_ids))
    return {
        "paper_algorithm": paper_algorithm,
        "private_query_estimate": float(estimate),
        "private_query_truth": truth,
        "purchased_privacy": float(purchased_privacy),
        "selected_fraction": len(selected) / len(case.seller_ids),
        **extra,
    }


@dataclass
class _PrivacyProcurementAdapter:
    spec: MethodSpec
    params: Mapping[str, Any]

    def allocate(self, case: ProcurementInput, seed: int) -> MarketOutcome:
        method = getattr(self, f"_{self.spec.method_id}")
        return method(case, seed)

    def _fairquery_fixed_budget(self, case: ProcurementInput, seed: int) -> MarketOutcome:
        ordered = sorted(case.seller_ids, key=lambda seller: (case.reported_costs[seller], seller))
        n = len(ordered)
        budget = float(case.budget)
        k = 0
        for candidate in range(1, n):
            value = float(case.reported_costs[ordered[candidate - 1]])
            if value / (n - candidate) <= budget / candidate:
                k = candidate
        if k == 0:
            return _outcome((), {}, _query_diagnostics(case, (), n / 2, 0.0, "Ghosh-Roth FairQuery"))
        selected = tuple(ordered[:k])
        threshold = min(budget / k, float(case.reported_costs[ordered[k]]) / (n - k))
        payments = {seller: Decimal(str(threshold)) for seller in selected}
        rng = np.random.default_rng(seed)
        estimate = sum(case.metadata["private_bits"][seller] for seller in selected)
        estimate += (n - k) / 2 + rng.laplace(0.0, n - k)
        return _outcome(
            selected,
            payments,
            _query_diagnostics(
                case, selected, estimate, k / (n - k), "Ghosh-Roth FairQuery", privacy_epsilon=1 / (n - k), privacy_cost_semantics="linear_per_epsilon", contract_violation=sum(payments.values(), Decimal("0")) > case.budget
            ),
        )

    def _min_cost_privacy_auction(self, case: ProcurementInput, seed: int) -> MarketOutcome:
        ordered = sorted(case.seller_ids, key=lambda seller: (case.reported_costs[seller], seller))
        n = len(ordered)
        alpha = float(case.metadata.get("target_accuracy", 0.3))
        alpha_prime = alpha / (0.5 + math.log(3.0))
        k = min(n - 1, max(1, math.ceil((1.0 - alpha_prime) * n)))
        selected = tuple(ordered[:k])
        threshold = case.reported_costs[ordered[k]]
        payments = {seller: threshold for seller in selected}
        rng = np.random.default_rng(seed)
        estimate = sum(case.metadata["private_bits"][seller] for seller in selected)
        estimate += (n - k) / 2 + rng.laplace(0.0, alpha_prime * n)
        epsilon = 1.0 / (alpha_prime * n)
        return _outcome(
            selected,
            payments,
            _query_diagnostics(
                case, selected, estimate, k * epsilon, "Ghosh-Roth MinCostAuction", privacy_epsilon=epsilon, privacy_cost_semantics="reported_total_at_contract", contract_violation=False
            ),
        )

    def _single_minded_query(self, case: ProcurementInput, seed: int) -> MarketOutcome:
        del seed
        requirements = case.metadata["privacy_requirements"]
        budget = float(case.public_budget if hasattr(case, "public_budget") else case.budget)
        vector = np.asarray([float(requirements[seller]) for seller in case.seller_ids])
        low, high = 0.0, max(1.0, math.sqrt(budget) / max(float(np.min(vector)), 1e-12))
        for _ in range(64):
            scale = (low + high) / 2
            thresholds = np.minimum(1.0, scale * vector)
            if float(np.sum(thresholds**2)) <= budget:
                low = scale
            else:
                high = scale
        thresholds = {seller: float(min(1.0, low * requirements[seller])) for seller in case.seller_ids}
        selected = tuple(
            seller for seller in case.seller_ids if float(case.reported_costs[seller]) <= thresholds[seller]
        )
        payments = {seller: Decimal(str(thresholds[seller])) for seller in selected}
        estimate = sum(case.metadata["private_bits"][seller] for seller in selected)
        estimate += 0.5 * (len(case.seller_ids) - len(selected))
        purchased = sum(float(requirements[seller]) for seller in selected)
        return _outcome(
            selected,
            payments,
            _query_diagnostics(case, selected, estimate, purchased, "Zhang et al. SingleMindedQuery", contract_violation=float(np.sum(np.asarray(list(thresholds.values())) ** 2)) > budget + 1e-9),
        )

    def _privacy_take_it_or_leave_it(self, case: ProcurementInput, seed: int) -> MarketOutcome:
        rng = np.random.default_rng(seed)
        epsilon = float(self.params.get("epsilon", 0.25))
        eta = float(self.params.get("eta", 0.5))
        target = max(1, math.ceil(0.6 * len(case.seller_ids)))
        order = list(rng.permutation(case.seller_ids))
        selected: list[str] = []
        payments: dict[str, Decimal] = {}
        epoch = 1
        for seller in order:
            offer = Decimal(str((1.0 + eta) ** epoch))
            if case.reported_costs[seller] * Decimal(str(2 * epsilon)) <= offer:
                selected.append(str(seller))
                payments[str(seller)] = offer
            if len(selected) >= target:
                break
            epoch += 1
        chosen = tuple(selected)
        estimate = sum(case.metadata["private_bits"][seller] for seller in chosen)
        estimate += 0.5 * (len(case.seller_ids) - len(chosen))
        return _outcome(
            chosen,
            payments,
            _query_diagnostics(
                case, chosen, estimate, len(chosen) * epsilon, "Ligett-Roth Take-It-or-Leave-It", privacy_epsilon=epsilon, epochs=epoch, contract_violation=len(chosen) < target
            ),
        )

    def _correlated_cost_privacy_auction(self, case: ProcurementInput, seed: int) -> MarketOutcome:
        del seed
        bits = case.metadata["private_bits"]
        correlation = case.metadata.get("cost_data_correlation", "independent")
        multiplier = {
            "positive": lambda bit: 1.25 if bit else 0.9,
            "negative": lambda bit: 0.9 if bit else 1.25,
            "independent": lambda bit: 1.0,
        }[correlation]
        ordered = sorted(
            case.seller_ids,
            key=lambda seller: (float(case.reported_costs[seller]) * multiplier(bits[seller]), seller),
        )
        selected = []
        spent = Decimal("0")
        for seller in ordered:
            price = case.reported_costs[seller]
            if spent + price <= case.budget:
                selected.append(seller)
                spent += price
        chosen = tuple(selected)
        payments = {seller: case.reported_costs[seller] for seller in chosen}
        estimate = sum(bits[seller] for seller in chosen) + 0.5 * (len(bits) - len(chosen))
        return _outcome(
            chosen,
            payments,
            _query_diagnostics(
                case, chosen, estimate, float(len(chosen)), "Fleischer-Lyu correlated-cost auction", correlation_model=correlation, contract_violation=spent > case.budget
            ),
        )

    def _recommender_privacy_auction(self, case: ProcurementInput, seed: int) -> MarketOutcome:
        rng = np.random.default_rng(seed)
        ordered = sorted(case.seller_ids, key=lambda seller: (case.reported_costs[seller], seller))
        selected = []
        spent = Decimal("0")
        for rank, seller in enumerate(ordered, start=1):
            threshold = case.budget / Decimal(str(2 * rank))
            if case.reported_costs[seller] <= threshold and spent + threshold <= case.budget:
                selected.append(seller)
                spent += threshold
        chosen = tuple(selected)
        payments = {
            seller: case.budget / Decimal(str(2 * (index + 1)))
            for index, seller in enumerate(chosen)
        }
        epsilon = 1.0 / max(1, len(chosen))
        estimate = sum(case.metadata["private_bits"][seller] for seller in chosen)
        estimate += 0.5 * (len(case.seller_ids) - len(chosen)) + rng.laplace(0.0, 1 / epsilon)
        return _outcome(
            chosen,
            payments,
            _query_diagnostics(
                case, chosen, estimate, len(chosen) * epsilon, "Dandekar-Fawaz-Ioannidis privacy auction", privacy_epsilon=epsilon, contract_violation=sum(payments.values(), Decimal("0")) > case.budget
            ),
        )

    @staticmethod
    def _variance_optimum(case: ProcurementInput, excluded: str | None = None):
        sellers = tuple(seller for seller in case.seller_ids if seller != excluded)
        menus = case.metadata["variance_menus"]
        target = float(case.metadata["variance_target"])
        best = None
        choices = (None, 0, 1)
        for selection in itertools.product(choices, repeat=len(sellers)):
            precision = 0.0
            cost = 0.0
            picked = {}
            for seller, option_index in zip(sellers, selection):
                if option_index is None:
                    continue
                option = menus[seller][option_index]
                precision += 1.0 / float(option["variance"])
                cost += float(option["cost"])
                picked[seller] = option_index
            if precision <= 0 or 1.0 / precision > target:
                continue
            candidate = (cost, tuple(sorted(picked.items())))
            if best is None or candidate < best:
                best = candidate
        return best

    def _accuracy_for_sale(self, case: ProcurementInput, seed: int) -> MarketOutcome:
        del seed
        optimum = self._variance_optimum(case)
        if optimum is None:
            return _outcome((), {}, _query_diagnostics(case, (), len(case.seller_ids) / 2, 0.0, "Accuracy for Sale VCG", contract_violation=True))
        optimum_cost, picked_items = optimum
        picked = dict(picked_items)
        payments = {}
        menus = case.metadata["variance_menus"]
        for seller, option_index in picked.items():
            without = self._variance_optimum(case, excluded=seller)
            own_cost = float(menus[seller][option_index]["cost"])
            payment = own_cost if without is None else max(own_cost, without[0] - (optimum_cost - own_cost))
            payments[seller] = Decimal(str(payment))
        selected = tuple(sorted(picked))
        achieved_precision = sum(
            1.0 / float(menus[seller][option_index]["variance"])
            for seller, option_index in picked.items()
        )
        achieved_variance = 1.0 / achieved_precision
        estimate = sum(case.metadata["private_bits"][seller] for seller in selected)
        estimate += 0.5 * (len(case.seller_ids) - len(selected))
        return _outcome(
            selected,
            payments,
            _query_diagnostics(
                case, selected, estimate, float(len(selected)), "Accuracy for Sale VCG", achieved_variance=achieved_variance, allocation_cost=optimum_cost, selected_menu_costs={seller: float(menus[seller][option_index]["cost"]) for seller, option_index in picked.items()}, contract_violation=achieved_variance > float(case.metadata["variance_target"]) + 1e-12
            ),
        )


def register_privacy_procurement_methods(registry: MethodRegistry) -> None:
    entries = (
        _spec("fairquery_fixed_budget", "Ghosh & Roth 2015", "selling_privacy_auction", "FairQuery fixed-budget mechanism", stochastic=True, setting="P-PRIVACY-BUDGET"),
        _spec("min_cost_privacy_auction", "Ghosh & Roth 2015", "selling_privacy_auction", "MinCostAuction fixed-accuracy mechanism", stochastic=True, setting="P-PRIVACY-ACCURACY"),
        _spec("single_minded_query", "Zhang et al. 2020", "selling_data_privacy_constraints", "Uniform-prior threshold optimization core", deviations=("personalized-DP PE query stage omitted",), setting="P-PRIVACY-BUDGET"),
        _spec("privacy_take_it_or_leave_it", "Ligett & Roth 2012", "take_it_or_leave_it_privacy", "Geometric posted-offer core", stochastic=True, deviations=("paper epoch sizes, noisy stopping, and second private statistic stage omitted",), setting="P-PRIVACY-ACCURACY"),
        _spec("correlated_cost_privacy_auction", "Fleischer & Lyu 2012", "correlated_privacy_auction", "Bayesian correlated-cost allocation specialization", deviations=("finite uniform conditional-cost specialization",), setting="P-PRIVACY-BUDGET"),
        _spec("recommender_privacy_auction", "Dandekar et al. 2012", "privacy_auction_recommender", "5-approximate threshold allocation specialization", stochastic=True, deviations=("binary-statistic specialization replaces matrix-factorization loss",), setting="P-PRIVACY-BUDGET"),
        _spec("accuracy_for_sale", "Cummings et al. 2015", "accuracy_for_sale", "Discrete variance allocation plus VCG externality payments", setting="P-PRIVACY-ACCURACY"),
    )
    for spec in entries:
        registry.register(spec, lambda params, spec=spec: _PrivacyProcurementAdapter(spec, params))


__all__ = ["register_privacy_procurement_methods"]
