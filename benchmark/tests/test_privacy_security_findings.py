from __future__ import annotations

from datamechbench.metrics import MetricValue
from datamechbench.models import BenchmarkResult
from datamechbench.privacy_security_findings import build_privacy_security_findings


def _result(method: str, case: str, error: float) -> BenchmarkResult:
    return BenchmarkResult(
        run_id=f"{method}-{case}",
        track="valuation",
        method_id=method,
        case_id=case,
        seed=0,
        status="completed",
        metrics={"post_deletion_tail_utility_ratio": MetricValue(error)},
        runtime_seconds=0.0,
        metadata={
            "benchmark_setting": "V-DELETION-RISK",
            "independent_block": case,
        },
    )


def test_findings_quantify_paired_tail_risk_improvement() -> None:
    findings = build_privacy_security_findings(
        (
            _result("derdava_shapley", "c1", 0.5),
            _result("risk_derdava_shapley", "c1", 0.8),
            _result("derdava_shapley", "c2", 0.4),
            _result("risk_derdava_shapley", "c2", 0.75),
        )
    )
    finding = next(row for row in findings if row.finding_id == "deletion-tail-risk")

    assert finding.case_count == 2
    assert finding.effect_size == 0.325
    assert finding.status == "observed"
    assert "privacy-exposure-accuracy" not in {
        row.finding_id for row in findings
    }
