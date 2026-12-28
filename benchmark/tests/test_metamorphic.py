from __future__ import annotations

import json
from pathlib import Path

from datamechbench.metamorphic import audit_reference_outcomes, write_metamorphic_audit


BENCHMARK_ROOT = Path(__file__).parents[1]
RESULTS = BENCHMARK_ROOT / "reproduction" / "reference_run" / "raw_results.jsonl"
SUITE = BENCHMARK_ROOT / "catalog" / "headline_suite.yaml"


def test_metamorphic_audit_covers_all_headline_methods_and_operators() -> None:
    checks = audit_reference_outcomes(RESULTS, SUITE)

    assert len({check.method_id for check in checks}) == 17
    assert {check.operator for check in checks} == {
        "mapping_order",
        "participant_relabel_roundtrip",
        "monetary_unit_roundtrip",
    }
    assert len(checks) == 51
    assert sum(check.status == "passed" for check in checks) == 45
    assert sum(check.status == "not_applicable" for check in checks) == 6
    assert all(check.status != "failed" for check in checks)


def test_metamorphic_writer_is_machine_readable_and_fail_closed(tmp_path: Path) -> None:
    target = tmp_path / "audit.json"
    payload = write_metamorphic_audit(RESULTS, target, suite_path=SUITE)

    observed = json.loads(target.read_text(encoding="utf-8"))
    assert observed == payload
    assert observed["passed"] is True
    assert observed["headline_method_count"] == 17
    assert observed["status_counts"] == {"not_applicable": 6, "passed": 45}
