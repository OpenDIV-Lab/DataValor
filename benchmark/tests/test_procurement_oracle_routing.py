from __future__ import annotations

from datamechbench.models import ProcurementCase
from datamechbench.runner import BenchmarkConfig, run_benchmark
from datamechbench.settings.procurement import (
    make_procurement_concentration_cases,
    make_procurement_submodular_cases,
)


def _run_without_configured_oracle(case: ProcurementCase):
    config = BenchmarkConfig(
        name="evaluator-oracle-test",
        output_dir="unused",
        seeds=(0,),
        methods={
            "valuation": {},
            "procurement": {"generalized_proportional_share": {}},
            "trading": {},
        },
        case_ids={
            "valuation": (),
            "procurement": (case.case_id,),
            "trading": (),
        },
    )
    rows = run_benchmark(config, cases={"procurement": (case,)})
    assert len(rows) == 1
    return rows[0]


def test_exact_metadata_oracle_is_evaluator_owned() -> None:
    case = next(
        item
        for item in make_procurement_concentration_cases()
        if item.case_id == "PCONC-moderate-b3"
    )

    row = _run_without_configured_oracle(case)

    assert row.metrics["oracle_ratio"].applicable is True
    assert row.metrics["oracle_utility"].value == case.metadata["exact_opt_utility"]
    assert row.metrics["oracle_ratio"].value == (
        row.metrics["realized_utility"].value / case.metadata["exact_opt_utility"]
    )
    assert 0.0 <= row.metrics["oracle_ratio"].value <= 1.0


def test_submodular_oracle_is_enumerated_without_comparison_method() -> None:
    case = next(
        item
        for item in make_procurement_submodular_cases()
        if item.case_id == "PSMOD-coverage-b50"
    )

    row = _run_without_configured_oracle(case)

    assert row.metrics["oracle_ratio"].applicable is True
    assert 0.0 <= row.metrics["oracle_ratio"].value <= 1.0
    assert row.metrics["oracle_utility"].value >= row.metrics["realized_utility"].value

