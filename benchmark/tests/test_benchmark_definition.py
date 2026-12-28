from copy import deepcopy

import pytest
from datamechbench.benchmark_definition import (
    load_benchmark_definition,
    validate_benchmark_definition,
)
from datamechbench.headline_suite import load_headline_suite
from datamechbench.runner import build_cases, build_registry, load_config


def _validated_definition():
    definition = load_benchmark_definition()
    validate_benchmark_definition(definition, build_registry(), build_cases())
    return definition


def test_definition_exposes_three_complete_tasks_and_eight_dimensions():
    definition = _validated_definition()

    assert tuple(definition.tasks) == ("valuation", "procurement", "trading")
    assert {item.dimension_id for item in definition.evaluation_dimensions} == {
        "decision_performance",
        "economic_constraints",
        "strategic_evidence",
        "privacy_evidence",
        "security_robustness",
        "structural_response",
        "resource_use",
        "provenance",
    }
    descriptions = {
        item.dimension_id: item.description
        for item in definition.evaluation_dimensions
    }
    assert descriptions["decision_performance"] == (
        "Track-native utility, welfare, or valuation accuracy."
    )
    assert "unilateral manipulation" in descriptions["security_robustness"]
    for task in definition.tasks.values():
        assert len(task.representative_settings) >= 2
        assert task.structural_axes
        assert task.scope_limits
        assert len(task.extended_method_ids) >= 10
        assert set(task.reference_method_ids) <= set(task.extended_method_ids)


def test_reference_tier_is_exactly_the_frozen_headline_suite():
    definition = _validated_definition()
    headline = load_headline_suite()

    for track, task in definition.tasks.items():
        assert task.reference_method_ids == headline.flagships[track].method_ids


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("method", "unknown method"),
        ("metric", "unknown metric"),
        ("case_type", "unknown case type"),
        ("setting", "unknown setting"),
        ("short_suite", "at least 10"),
    ],
)
def test_definition_fails_closed_on_catalog_drift(mutation, message):
    definition = deepcopy(load_benchmark_definition())
    task = definition.tasks["valuation"]
    if mutation == "method":
        task.extended_method_ids = (*task.extended_method_ids[:-1], "missing_method")
    elif mutation == "metric":
        task.primary_metrics[0].metric_id = "missing_metric"
    elif mutation == "case_type":
        task.case_types = ("missing_case_type",)
    elif mutation == "setting":
        task.representative_settings[0].setting_id = "MISSING-SETTING"
    else:
        task.extended_method_ids = task.extended_method_ids[:9]

    with pytest.raises(ValueError, match=message):
        validate_benchmark_definition(definition, build_registry(), build_cases())


def test_extended_methods_are_compatible_with_declared_task_case_types():
    definition = _validated_definition()
    registry = build_registry()

    for track, task in definition.tasks.items():
        for method_id in task.extended_method_ids:
            spec = next(item for item in registry.specs(track) if item.method_id == method_id)
            assert spec.supported_case_types.intersection(task.case_types)


def test_extended_core_config_executes_the_declared_suite_on_every_representative_setting():
    definition = _validated_definition()
    config = load_config("benchmark/configs/extended_core.yaml")
    cases = build_cases()

    assert config.seeds == (0,)
    for track, task in definition.tasks.items():
        assert tuple(config.methods[track]) == task.extended_method_ids
        by_id = {case.case_id: case for case in cases[track]}
        observed_settings = {
            str(by_id[case_id].metadata["benchmark_setting"])
            for case_id in config.case_ids[track]
        }
        assert observed_settings == {
            setting.setting_id for setting in task.representative_settings
        }

