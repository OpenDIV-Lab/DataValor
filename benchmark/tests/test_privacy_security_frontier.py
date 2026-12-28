from __future__ import annotations

from dataclasses import replace

from datamechbench.metrics import MetricValue
from datamechbench.models import BenchmarkResult
from datamechbench.privacy_security_frontier import (
    build_privacy_security_case_matrix,
    build_privacy_security_frontiers,
)


def _result(method: str, case: str, *, error: float, payment: float) -> BenchmarkResult:
    return BenchmarkResult(
        run_id=f"{method}-{case}",
        track="procurement",
        method_id=method,
        case_id=case,
        seed=0,
        status="completed",
        metrics={
            "private_query_absolute_error": MetricValue(error),
            "total_payment": MetricValue(payment),
            "purchased_privacy": MetricValue(1.0),
            "budget_violation": MetricValue(False),
            "privacy_contract_violation": MetricValue(False),
        },
        runtime_seconds=0.0,
        metadata={
            "benchmark_setting": "P-PRIVACY-BUDGET",
            "case_type": "privacy_procurement",
            "independent_block": case,
            "threat_model_id": "strategic-private-privacy-cost",
            "protected_object": "private bits and privacy valuations",
            "regime": "independent",
        },
    )


def _valuation_result(method: str, *, utility: float, runtime: float) -> BenchmarkResult:
    return BenchmarkResult(
        run_id=method,
        track="valuation",
        method_id=method,
        case_id="v1",
        seed=0,
        status="completed",
        metrics={
            "utility_recovery": MetricValue(utility),
            "runtime_seconds": MetricValue(runtime),
        },
        runtime_seconds=runtime,
        metadata={"benchmark_setting": "V-CONTRIBUTION", "case_type": "real_owner_data"},
    )


def test_frontier_is_panel_local_and_marks_dominated_method() -> None:
    results = (
        _valuation_result("dp_tnn_shapley", utility=0.8, runtime=1.0),
        _valuation_result("dp_knn_shapley", utility=0.5, runtime=2.0),
    )
    rows = build_privacy_security_frontiers(results)
    panel = {row.method_id: row for row in rows if row.panel_id == "PV-FIXED-DP"}

    assert panel["dp_tnn_shapley"].on_frontier
    assert not panel["dp_knn_shapley"].on_frontier


def test_case_matrix_preserves_threat_model_and_independent_block() -> None:
    rows = build_privacy_security_case_matrix((_result("fairquery_fixed_budget", "c1", error=1.0, payment=2.0),))

    assert rows[0].case_id == "c1"
    assert rows[0].threat_model_id == "strategic-private-privacy-cost"
    assert rows[0].independent_block == "c1"
    assert rows[0].method_count == 1


def test_case_matrix_emits_configured_case_with_no_observations() -> None:
    rows = build_privacy_security_case_matrix(
        (_result("fairquery_fixed_budget", "c1", error=1.0, payment=2.0),),
        expected_cases={
            ("procurement", "P-PRIVACY-BUDGET"): frozenset({"c1", "c2"})
        },
    )
    missing = next(row for row in rows if row.case_id == "c2")

    assert missing.method_count == 0
    assert missing.completed_method_count == 0
    assert missing.observation_count == 0


def test_frontier_requires_every_configured_case_and_axis() -> None:
    rows = build_privacy_security_frontiers(
        (_result("fairquery_fixed_budget", "c1", error=1.0, payment=2.0),),
        expected_cases={
            ("procurement", "P-PRIVACY-BUDGET"): frozenset({"c1", "c2"})
        },
    )
    row = next(item for item in rows if item.method_id == "fairquery_fixed_budget")

    assert row.coverage_ratio == 0.5
    assert not row.eligible


def test_single_complete_method_panel_is_evidence_only_not_frontier() -> None:
    rows = build_privacy_security_frontiers(
        (_result("fairquery_fixed_budget", "c1", error=1.0, payment=2.0),)
    )
    row = next(item for item in rows if item.method_id == "fairquery_fixed_budget")

    assert row.constraint_status == "evidence_only_sparse_panel"
    assert row.eligible is False
    assert row.on_frontier is False


def test_frontier_requires_every_configured_seed_cell() -> None:
    first = _valuation_result("dp_tnn_shapley", utility=0.8, runtime=1.0)
    second = _valuation_result("dp_knn_shapley", utility=0.7, runtime=1.0)
    rows = build_privacy_security_frontiers(
        (first, replace(first, run_id="tnn-seed1", seed=1), second),
        expected_cases={("valuation", "V-CONTRIBUTION"): frozenset({"v1"})},
        expected_cells={
            ("valuation", "V-CONTRIBUTION"): frozenset({("v1", 0), ("v1", 1)})
        },
    )
    panel = {row.method_id: row for row in rows if row.panel_id == "PV-FIXED-DP"}

    assert panel["dp_knn_shapley"].coverage_ratio == 0.5
    assert panel["dp_knn_shapley"].eligible is False
    assert panel["dp_tnn_shapley"].on_frontier is False
