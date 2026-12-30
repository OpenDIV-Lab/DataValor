from dataclasses import replace

import pytest
from datamechbench.data import make_procurement_cases
from datamechbench.expectations import load_metric_definitions
from datamechbench.methods.procurement import register_procurement_methods
from datamechbench.metrics import MetricValue, evaluate_procurement_metrics
from datamechbench.registry import MethodRegistry


@pytest.fixture(scope="module")
def purchase():
    case = next(c for c in make_procurement_cases(seed=42) if c.case_id == "P-C-add-b50")
    registry = MethodRegistry()
    register_procurement_methods(registry)
    method = registry.create("cheapest_first")
    outcome = method.allocate(case.public, 0)
    assert len(outcome.selected_ids) >= 2

    def evaluate(rows, existing=()):
        delivery = {"existing_ids": existing, "by_seller": dict(zip(outcome.selected_ids, rows))}
        annotated = replace(case, metadata={**case.metadata, "delivery_records": delivery})
        return evaluate_procurement_metrics(annotated, outcome, method.spec)[
            "new_usable_record_share"
        ]

    assert "new_usable_record_share" not in evaluate_procurement_metrics(case, outcome, method.spec)
    return evaluate, len(outcome.selected_ids)


def test_usable_share_matches_issue_example(purchase):
    evaluate, n = purchase
    rows = [[{"id": str(i), "usable": True} for i in range(100)]] + [[]] * (n - 1)
    assert evaluate(rows, [str(i) for i in range(70)]) == MetricValue(0.3)


def test_count_distinct_ids_but_charge_every_row(purchase):
    evaluate, n = purchase
    good = {"id": "a", "usable": True}
    bad = {"id": "b", "usable": False}
    rows = [[good, bad], [good, dict(bad, usable=True), bad]] + [[]] * (n - 2)
    assert evaluate(rows) == MetricValue(2 / 5)
    assert evaluate(rows[::-1], ["a", "b"]) == MetricValue(0)


def test_empty_and_unknown_are_not_zero(purchase):
    evaluate, n = purchase
    assert evaluate([[]] * n) == MetricValue.na("no_delivery")
    assert evaluate([[]] * (n - 1)) == MetricValue.na("missing_delivery_records")
    assert evaluate([[]] * n, None) == MetricValue.na("missing_delivery_records")


@pytest.mark.parametrize(
    "row",
    [
        None,
        {},
        {"id": "a"},
        {"id": "", "usable": True},
        {"id": "a", "usable": "false"},
        {"id": "a", "usable": 1},
    ],
)
def test_incomplete_delivery_cannot_silently_inflate_share(purchase, row):
    evaluate, n = purchase
    assert evaluate([[row]] + [[]] * (n - 1)) == MetricValue.na("invalid_delivery_record")


def test_usable_share_is_a_procurement_diagnostic():
    definition = load_metric_definitions()["new_usable_record_share"]
    assert definition.track == "procurement"
    assert definition.ranking_role == "diagnostic"
    assert "realized_utility" in definition.companion_metrics


def test_only_selected_sellers_contribute():
    from datamechbench.metrics import new_usable_record_share

    delivery = {
        "existing_ids": [],
        "by_seller": {"a": [{"id": "one", "usable": False}], "b": [{"id": "two", "usable": True}]},
    }
    assert new_usable_record_share(delivery, ["a"]) == MetricValue(0)
    assert new_usable_record_share(delivery, ["b"]) == MetricValue(1)
    assert new_usable_record_share(delivery, []) == MetricValue.na("no_delivery")
