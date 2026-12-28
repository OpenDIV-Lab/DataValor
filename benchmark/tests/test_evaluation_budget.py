from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from datamechbench.evaluation_budget import (
    load_evaluation_budget,
    validate_evaluation_budget,
    validate_evaluation_ledger,
)


ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "benchmark" / "catalog" / "evaluation_ledger.yaml"


def test_released_budget_covers_every_public_method_suite() -> None:
    contract = load_evaluation_budget()
    summary = validate_evaluation_budget(contract)

    assert summary == {
        "valid": True,
        "contract_id": "datamechbench-evaluation-budget-v1",
        "suite_count": 2,
        "track_count": 3,
        "declared_comparisons": 61,
    }


def test_budget_rejects_heldout_parameter_selection() -> None:
    contract = load_evaluation_budget()
    suites = dict(contract.suites)
    suites["extended"] = replace(suites["extended"], heldout_access="allowed")

    with pytest.raises(ValueError, match="held-out access must be forbidden"):
        validate_evaluation_budget(replace(contract, suites=suites))


def test_budget_rejects_method_count_drift() -> None:
    contract = load_evaluation_budget()
    counts = {track: dict(item) for track, item in contract.declared_method_counts.items()}
    counts["valuation"]["extended"] -= 1

    with pytest.raises(ValueError, match="valuation/extended"):
        validate_evaluation_budget(replace(contract, declared_method_counts=counts))


def test_budget_requires_three_unique_seeds_and_external_data_disclosure() -> None:
    contract = load_evaluation_budget()
    suites = dict(contract.suites)
    suites["reference"] = replace(
        suites["reference"], seeds=(1, 1), external_data_policy="optional"
    )

    with pytest.raises(ValueError, match="three unique fixed seeds") as error:
        validate_evaluation_budget(replace(contract, suites=suites))
    assert "external data must require declaration" in str(error.value)


def test_released_ledger_binds_configs_and_separates_smoke_from_paper_suite() -> None:
    assert validate_evaluation_ledger(LEDGER, repository_root=ROOT) == {
        "valid": True,
        "ledger_id": "datamechbench-evaluation-ledger-v1",
        "suite_count": 2,
        "paper_ready_suite_count": 1,
        "smoke_only_suite_count": 1,
    }


def test_ledger_rejects_heldout_selection_and_excess_trials(tmp_path: Path) -> None:
    payload = yaml.safe_load(LEDGER.read_text(encoding="utf-8"))
    payload["suites"]["extended"]["heldout_accessed_during_selection"] = True
    payload["suites"]["extended"]["candidate_trials_per_method_setting"] = 21
    changed = tmp_path / "ledger.yaml"
    changed.write_text(yaml.safe_dump(payload), encoding="utf-8")

    with pytest.raises(ValueError, match="held-out access") as error:
        validate_evaluation_ledger(changed, repository_root=ROOT)
    assert "candidate trials exceed budget" in str(error.value)
