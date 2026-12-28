from __future__ import annotations

from datamechbench.benchmark_definition import load_benchmark_definition
from datamechbench.runner import build_cases, load_config, select_cases


def test_extended_evidence_selects_the_complete_representative_case_bank() -> None:
    definition = load_benchmark_definition()
    config = load_config("benchmark/configs/extended_evidence.yaml")
    catalog = build_cases()

    assert config.seeds == (1701, 2903, 4703)
    assert {
        track: len(select_cases(config, catalog, track))
        for track in definition.tasks
    } == {"valuation": 50, "procurement": 28, "trading": 32}
    for track, task in definition.tasks.items():
        selected = select_cases(config, catalog, track)
        assert not any(case.metadata.get("pilot", False) for case in selected)
        assert {case.metadata["benchmark_setting"] for case in selected} == {
            setting.setting_id for setting in task.representative_settings
        }
        assert tuple(config.methods[track]) == task.extended_method_ids


def test_setting_selector_does_not_admit_unrelated_cases() -> None:
    config = load_config("benchmark/configs/extended_evidence.yaml")
    catalog = build_cases()

    selected_ids = {
        case.case_id for case in select_cases(config, catalog, "valuation")
    }

    assert "C-add" not in selected_ids
    assert "C-real-clean" not in selected_ids
    assert "VCONT-breast_cancer" in selected_ids
    assert "VREP-digits-c4" in selected_ids

