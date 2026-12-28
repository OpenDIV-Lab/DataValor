from __future__ import annotations

import math
from decimal import Decimal

import pytest

from datamechbench.metrics import evaluate_procurement_metrics
from datamechbench.models import ProcurementInput
from datamechbench.runner import build_registry
from datamechbench.settings.privacy_security import make_privacy_procurement_cases


PAPER_METHODS = (
    "fairquery_fixed_budget",
    "min_cost_privacy_auction",
    "single_minded_query",
    "privacy_take_it_or_leave_it",
    "correlated_cost_privacy_auction",
    "recommender_privacy_auction",
    "accuracy_for_sale",
)


@pytest.mark.parametrize("method_id", PAPER_METHODS)
def test_privacy_procurement_methods_run_on_paper_setting(method_id: str) -> None:
    method = build_registry().create(method_id, {})
    setting = next(iter(method.spec.supported_settings))
    case = next(
        case
        for case in make_privacy_procurement_cases(seed=17)
        if case.metadata["benchmark_setting"] == setting
    )
    output = method.allocate(case.public, seed=19)
    metrics = evaluate_procurement_metrics(
        case, output, method.spec, method=method, seed=19
    )

    assert set(output.selected_ids) <= set(case.public.seller_ids)
    assert output.diagnostics["paper_algorithm"]
    assert math.isfinite(metrics["private_query_absolute_error"].value)
    assert metrics["purchased_privacy"].value >= 0.0
    assert metrics["privacy_payment_efficiency"].applicable
    assert metrics["privacy_contract_violation"].value is False
    if method_id in {"fairquery_fixed_budget", "min_cost_privacy_auction"}:
        assert metrics["privacy_ir_violation_count"].value == 0
        assert metrics["privacy_max_deviation_gain"].value <= 1e-9
        assert metrics["privacy_profitable_deviation_count"].value == 0
        assert metrics["privacy_allocation_monotonicity_violation"].value == 0
    if method_id == "accuracy_for_sale":
        assert metrics["variance_menu_ir_violation_count"].value == 0


def test_privacy_procurement_case_matrix_has_correlation_and_contract_regimes() -> None:
    cases = make_privacy_procurement_cases(seed=23)

    assert len(cases) >= 9
    assert {case.metadata["cost_data_correlation"] for case in cases} == {
        "negative",
        "independent",
        "positive",
    }
    assert {case.metadata["contract"] for case in cases} >= {"fixed_budget", "fixed_accuracy"}
    assert all(case.public.metadata["private_bits"] for case in cases)
    by_block = {}
    for case in cases:
        block = case.metadata["independent_block"]
        by_block.setdefault(block, []).append(case)
    assert all(len(group) == 3 for group in by_block.values())
    for group in by_block.values():
        first = group[0].public.metadata
        assert all(item.public.metadata["private_bits"] == first["private_bits"] for item in group)
        assert all(item.public.metadata["privacy_requirements"] == first["privacy_requirements"] for item in group)
        cost_multisets = {
            tuple(sorted(item.public.reported_costs.values())) for item in group
        }
        assert len(cost_multisets) == 1


def _paper_toy() -> ProcurementInput:
    sellers = ("p0", "p1", "p2", "p3")
    costs = {
        "p0": Decimal("0.1"),
        "p1": Decimal("0.2"),
        "p2": Decimal("0.8"),
        "p3": Decimal("1.2"),
    }
    return ProcurementInput(
        seller_ids=sellers,
        reported_costs=costs,
        budget=Decimal("2"),
        utility=lambda selected: float(len(selected)),
        seller_values={seller: 1.0 for seller in sellers},
        metadata={
            "private_bits": {"p0": 1, "p1": 0, "p2": 1, "p3": 0},
            "privacy_requirements": {seller: 1.0 for seller in sellers},
            "target_accuracy": 0.3,
            "variance_target": 0.2,
            "variance_menus": {
                seller: (
                    {"variance": 1.0, "cost": float(costs[seller]) / 2},
                    {"variance": 0.25, "cost": float(costs[seller])},
                )
                for seller in sellers
            },
            "contract": "fixed_budget",
            "cost_data_correlation": "independent",
        },
    )


def test_fairquery_matches_paper_prefix_and_threshold_payment() -> None:
    output = build_registry().create("fairquery_fixed_budget", {}).allocate(_paper_toy(), 7)

    assert output.selected_ids == ("p0", "p1")
    assert {payment.amount for payment in output.payments} == {Decimal("0.4")}
    assert output.diagnostics["privacy_epsilon"] == pytest.approx(0.5)


def test_min_cost_auction_matches_k_lowest_and_critical_payment() -> None:
    output = build_registry().create("min_cost_privacy_auction", {}).allocate(_paper_toy(), 7)

    assert output.selected_ids == ("p0", "p1", "p2")
    assert {payment.amount for payment in output.payments} == {Decimal("1.2")}


@pytest.mark.parametrize(
    "method_id,setting",
    (
        ("fairquery_fixed_budget", "P-PRIVACY-BUDGET"),
        ("min_cost_privacy_auction", "P-PRIVACY-ACCURACY"),
    ),
)
def test_ranked_privacy_auctions_pass_mechanism_specific_incentive_audit(
    method_id: str, setting: str
) -> None:
    method = build_registry().create(method_id, {})
    case = next(
        case
        for case in make_privacy_procurement_cases(seed=31)
        if case.metadata["benchmark_setting"] == setting
    )
    output = method.allocate(case.public, seed=5)
    metrics = evaluate_procurement_metrics(
        case, output, method.spec, method=method, seed=5
    )

    assert metrics["privacy_ir_violation_count"].value == 0
    assert metrics["privacy_max_deviation_gain"].value <= 1e-9
    assert metrics["privacy_profitable_deviation_count"].value == 0
    assert metrics["privacy_allocation_monotonicity_violation"].value == 0
