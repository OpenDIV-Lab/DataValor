import csv
from dataclasses import replace
from pathlib import Path

import pytest
from datamechbench.metrics import MetricValue
from datamechbench.models import BenchmarkResult
from datamechbench.privacy_security_catalog import load_privacy_security_catalog
from datamechbench.provenance import load_provenance
from datamechbench.runner import build_registry
from datamechbench.privacy_security_report import (
    build_privacy_security_rows,
    write_privacy_security_report,
)


def _result(*, method, family, case, setting, metric, value, reason="") -> BenchmarkResult:
    measured = MetricValue(value=value, applicable=value is not None, reason=reason)
    return BenchmarkResult(
        run_id=f"{method}-{case}",
        track="valuation",
        method_id=method,
        case_id=case,
        seed=0,
        status="completed",
        metrics={metric: measured},
        runtime_seconds=0.0,
        metadata={
            "method_family": family,
            "benchmark_setting": setting,
            "implementation_kind": "native",
        },
    )


def test_catalog_records_claim_threat_model_reference_and_fidelity():
    catalog = load_privacy_security_catalog()
    dp_tnn = catalog.entry("PV-FIXED-DP", "dp_tnn_shapley")
    assert dp_tnn.board == "privacy"
    assert dp_tnn.role == "primary_method"
    assert dp_tnn.status == "executable_primary"
    assert dp_tnn.primary_claim and dp_tnn.threat_model
    assert dp_tnn.reference_keys == ("privacy_friendly_data_valuation",)
    assert dp_tnn.implementation_fidelity

    truth = catalog.entry("SV-OVERVALUATION", "truth_shapley")
    assert truth.status == "catalogued_requires_setting"
    assert "hierarchical" in truth.required_work.lower()


def test_catalog_executable_methods_and_all_references_are_resolvable():
    catalog = load_privacy_security_catalog()
    registered = {spec.method_id for spec in build_registry().specs()}
    references = set(load_provenance().references)
    for entry in catalog.entries:
        assert set(entry.reference_keys) <= references
        if entry.status != "catalogued_requires_setting":
            assert entry.method_id in registered
    for board in ("privacy", "security"):
        assert sum(
            entry.board == board and entry.role == "primary_method"
            for entry in catalog.entries
        ) >= 10


def test_unrelated_general_method_cannot_enter_primary_board():
    results = (
        _result(method="dp_tnn_shapley", family="dp_tnn_shapley", case="c1", setting="V-CONTRIBUTION", metric="utility_recovery", value=0.8),
        _result(method="data_oob", family="data_oob", case="c1", setting="V-CONTRIBUTION", metric="utility_recovery", value=0.99),
    )
    rows = build_privacy_security_rows(results)
    assert {(row.panel_id, row.method_id) for row in rows} == {("PV-FIXED-DP", "dp_tnn_shapley")}
    assert rows[0].rank is None and rows[0].role == "primary_method"
    assert rows[0].panel_status == "evidence_only_sparse_panel"


def test_explicit_comparator_is_shown_but_never_receives_primary_rank():
    results = (
        _result(method="dp_tnn_shapley", family="dp_tnn_shapley", case="c1", setting="V-CONTRIBUTION", metric="utility_recovery", value=0.7),
        _result(method="knn_shapley", family="knn_shapley", case="c1", setting="V-CONTRIBUTION", metric="utility_recovery", value=0.9),
    )
    rows = [row for row in build_privacy_security_rows(results) if row.panel_id == "PV-FIXED-DP"]
    primary = next(row for row in rows if row.method_id == "dp_tnn_shapley")
    comparator = next(row for row in rows if row.method_id == "knn_shapley")
    assert primary.rank is None
    assert primary.panel_status == "evidence_only_sparse_panel"
    assert comparator.role == "comparator" and comparator.rank is None
    assert comparator.audit_status == "comparator_only"


def test_security_methods_only_rank_in_their_paper_attack_model():
    results = (
        _result(method="banzhaf_exact", family="data_banzhaf", case="noise", setting="V-UTILITY-NOISE", metric="noise_clean_rank_correlation", value=0.9),
        _result(method="banzhaf_exact", family="data_banzhaf", case="rep", setting="V-REPLICATION-ROBUSTNESS", metric="replication_reward_share_gain", value=0.1),
        _result(method="robust_volume_shapley", family="robust_volume_shapley", case="rep", setting="V-REPLICATION-ROBUSTNESS", metric="replication_reward_share_gain", value=0.2),
    )
    rows = build_privacy_security_rows(results)
    assert any(row.panel_id == "SV-UTILITY-NOISE" and row.method_id == "banzhaf_exact" and row.rank is None for row in rows)
    assert not any(row.panel_id == "SV-REPLICATION" and row.method_id == "banzhaf_exact" for row in rows)
    assert any(row.panel_id == "SV-REPLICATION" and row.method_id == "robust_volume_shapley" and row.rank is None for row in rows)


def test_panel_ranks_only_after_two_complete_primary_methods():
    results = (
        _result(method="dp_tnn_shapley", family="dp_tnn_shapley", case="c1", setting="V-CONTRIBUTION", metric="utility_recovery", value=0.8),
        _result(method="dp_knn_shapley", family="dp_knn_shapley", case="c1", setting="V-CONTRIBUTION", metric="utility_recovery", value=0.7),
    )
    rows = [row for row in build_privacy_security_rows(results) if row.panel_id == "PV-FIXED-DP"]

    assert {row.panel_status for row in rows} == {"comparative"}
    assert {row.method_id: row.rank for row in rows} == {
        "dp_tnn_shapley": 1,
        "dp_knn_shapley": 2,
    }


def test_panel_does_not_rank_when_one_method_misses_a_configured_seed():
    first = _result(method="dp_tnn_shapley", family="dp_tnn_shapley", case="c1", setting="V-CONTRIBUTION", metric="utility_recovery", value=0.8)
    second = _result(method="dp_knn_shapley", family="dp_knn_shapley", case="c1", setting="V-CONTRIBUTION", metric="utility_recovery", value=0.7)
    rows = build_privacy_security_rows(
        (
            first,
            replace(first, run_id="dp-tnn-seed1", seed=1),
            second,
        ),
        expected_cases={("valuation", "V-CONTRIBUTION"): frozenset({"c1"})},
        expected_cells={
            ("valuation", "V-CONTRIBUTION"): frozenset({("c1", 0), ("c1", 1)})
        },
    )

    assert all(row.rank is None for row in rows)
    assert next(row for row in rows if row.method_id == "dp_knn_shapley").coverage_ratio == 0.5


def test_catalogued_missing_implementation_stays_in_coverage_not_ranking(tmp_path: Path):
    results = (
        _result(method="banzhaf_exact", family="data_banzhaf", case="noise", setting="V-UTILITY-NOISE", metric="noise_clean_rank_correlation", value=0.9),
    )
    csv_path, markdown_path = write_privacy_security_report(results, tmp_path)
    with csv_path.open(encoding="utf-8") as stream:
        records = list(csv.DictReader(stream))
    assert {record["method_id"] for record in records} == {"banzhaf_exact"}
    markdown = markdown_path.read_text(encoding="utf-8")
    assert "# Privacy-First and Security-First Mechanism Leaderboards" in markdown
    assert "Truth-Shapley" in markdown and "catalogued_requires_setting" in markdown
    assert "General-mechanism diagnostics are not primary-board methods" in markdown
    assert "cross-board composite" in markdown
    assert (tmp_path / "privacy_security_panel_coverage.csv").is_file()


def test_configured_coverage_ignores_extra_cases_and_detects_missing_case():
    results = (
        _result(method="dp_tnn_shapley", family="dp_tnn_shapley", case="c1", setting="V-CONTRIBUTION", metric="utility_recovery", value=0.8),
        _result(method="dp_tnn_shapley", family="dp_tnn_shapley", case="extra", setting="V-CONTRIBUTION", metric="utility_recovery", value=0.1),
    )
    rows = build_privacy_security_rows(
        results,
        expected_cases={
            ("valuation", "V-CONTRIBUTION"): frozenset({"c1", "c2"})
        },
    )
    row = next(item for item in rows if item.method_id == "dp_tnn_shapley")

    assert row.case_count == 1
    assert row.eligible_case_count == 2
    assert row.coverage_ratio == pytest.approx(0.5)
    assert row.mean == pytest.approx(0.8)
    assert row.rank is None


def test_catalog_rejects_primary_entry_without_research_claim(tmp_path: Path):
    source = tmp_path / "bad.yaml"
    source.write_text("""
schema_version: '1.0'
panels:
  - {panel_id: P, board: privacy, track: valuation, setting: V, metric_id: m, direction: maximize, interpretation: x}
entries:
  - {panel_id: P, method_id: bad, display_name: Bad, role: primary_method, status: executable_primary, primary_claim: '', protected_object: scores, threat_model: attacker, reference_keys: [r], implementation_fidelity: exact, required_work: none}
""", encoding="utf-8")
    with pytest.raises(ValueError, match="primary_claim"):
        load_privacy_security_catalog(source)
