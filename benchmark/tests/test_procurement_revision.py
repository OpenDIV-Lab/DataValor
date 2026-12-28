"""Regression checks for zero-cost procurement, public-feature utility and resource budgets."""

from decimal import Decimal
from fractions import Fraction
from types import SimpleNamespace

import numpy as np
import pytest
from datamechbench.feature_contract_market import feature_table, model_tables
from datamechbench.feature_market_analysis import hierarchical_mean
from datamechbench.models import ProcurementInput
from datamechbench.paper_replay_worker import UtilityBudget
from datamechbench.procurement_reference import allocation, critical_payment
from datamechbench.runner import build_registry


def test_free_positive_seller_and_critical_payment_match_rational_reference():
    owners = ("a", "b", "c")
    costs = (Fraction(0), Fraction(2), Fraction(3))
    values = tuple(
        Fraction(sum([6, 3, 1][i] for i in range(3) if mask >> i & 1)) for mask in range(8)
    )
    public = ProcurementInput(
        owners,
        {o: Decimal(str(c)) for o, c in zip(owners, costs)},
        Decimal(6),
        lambda chosen: float(values[sum(1 << owners.index(o) for o in chosen)]),
        dict(zip(owners, [6.0, 3.0, 1.0])),
    )
    for method, seed in [
        ("generalized_proportional_share", 0),
        ("cgl_randomized", 1),
        ("cgl_randomized", 2),
        ("cgl_randomized", 3),
    ]:
        outcome = build_registry().create(method).allocate(public, seed)
        expected = allocation(method, costs, Fraction(6), values, seed)
        assert "a" in outcome.selected_ids
        assert outcome.selected_ids == tuple(owners[i] for i in expected)
        for payment in outcome.payments:
            i = owners.index(payment.payee_id)
            ref = float(critical_payment(method, i, costs, Fraction(6), values, seed))
            assert float(payment.amount) == pytest.approx(ref, abs=1e-10)
            assert payment.amount + Decimal("1e-9") >= public.reported_costs[payment.payee_id]


def test_facility_function_is_normalized_monotone_and_diminishing_returns():
    coverage = np.array([[0.9, 0.1, 0.4], [0.2, 0.8, 0.5], [0.6, 0.5, 0.7]])
    values = feature_table(coverage)
    assert values[0] == 0
    assert 0 <= values.max() <= 1
    for small in range(8):
        for large in range(8):
            if small & large != small:
                continue
            for i in range(3):
                if large >> i & 1:
                    continue
                assert (
                    values[small | 1 << i] - values[small] + 1e-12
                    >= values[large | 1 << i] - values[large]
                    >= -1e-12
                )


def test_unpurchased_labels_do_not_fit_single_class_or_empty_predictor():
    ds = SimpleNamespace(
        x_train=np.arange(8.0).reshape(4, 2),
        x_test=np.array([[1.0, 2.0], [3.0, 4.0]]),
        y_train=np.array([0, 1, 1, 1]),
        y_test=np.array([0, 0]),
        split_seed=1,
    )
    first, _ = model_tables(ds, "classification", {"a": (0,), "b": (1, 2, 3)})
    changed, _ = model_tables(
        SimpleNamespace(**{**vars(ds), "y_train": np.array([0, 1, 0, 0])}),
        "classification",
        {"a": (0,), "b": (1, 2, 3)},
    )
    assert first[0] == changed[0] == 0.5
    assert first[1] == changed[1] == 1.0


def test_hierarchical_mean_does_not_overweight_platform_with_more_modes():
    rows = [
        dict(dataset_family="f", platform="a", price_mode=m, value=0.0)
        for m in ["oneoff", "usage", "sub"]
    ]
    rows.append(dict(dataset_family="f", platform="b", price_mode="sub", value=1.0))
    assert hierarchical_mean(rows, "value") == {"f": 0.5}


def test_utility_budget_is_shared_and_stops_before_next_expensive_call():
    b = UtilityBudget(2)
    calls = []
    f = b.wrap(lambda ids: calls.append(ids) or len(ids))
    assert f(("a",)) == 1
    assert f(()) == 0
    with pytest.raises(RuntimeError, match="budget exhausted"):
        f(("b",))
    assert b.used == 2 and b.exhausted and len(calls) == 2


def test_wall_timeout_preserves_failure_record_and_logs(tmp_path, monkeypatch):
    import subprocess

    from datamechbench.paper_replay import run_paper_replay

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", timeout)
    report = run_paper_replay(tmp_path / "inputs", tmp_path / "run", max_seconds=0.01)
    assert report["status"] == "wall_budget_exhausted" and not report["valid"]
    assert (tmp_path / "run/execution_report.json").is_file()
    with pytest.raises(ValueError, match="empty"):
        run_paper_replay(tmp_path / "inputs", tmp_path / "run")


def test_worker_records_query_exhaustion_during_runner_preparation(tmp_path, monkeypatch):
    import json
    import sys

    import datamechbench.paper_replay_worker as worker

    def fail(*args, **kwargs):
        raise worker.UtilityBudgetExceeded(1, 1)

    monkeypatch.setattr(worker, "execute", fail)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "worker",
            "--evidence-root",
            str(tmp_path / "inputs"),
            "--output",
            str(tmp_path),
            "--mode",
            "mechanisms",
            "--max-utility-calls",
            "1",
        ],
    )
    assert worker.main() == 1
    report = json.loads((tmp_path / "worker_report.json").read_text())
    assert report["utility_budget_exhausted"] and report["incomplete"] and not report["valid"]
    assert report["mechanism_utility_calls"] == 1
