"""Boundary checks for the frozen-table objective gap analysis."""

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "objective_stability", Path(__file__).resolve().parents[1] / "scripts/objective_gap.py"
)
analysis = importlib.util.module_from_spec(spec)
spec.loader.exec_module(analysis)


def game(feature, task):
    return dict(owner_ids=["a", "b"], feature_utility=feature, heldout_utility=task)


def case(cost_a="0.1", cost_b="0.2", budget="0.3"):
    return dict(costs={"a": cost_a, "b": cost_b}, budget=budget)


def test_decimal_boundary_includes_exactly_affordable_union():
    result = analysis.affordable_objective_gap(game([0, 1, 1, 2], [.5, .6, .7, .9]), case())
    assert result["affordable_sets"] == 4
    assert result["feature_best_mask"] == 3
    assert result["objective_gap"] == 0
    outside = analysis.affordable_objective_gap(
        game([0, 1, 1, 2], [.5, .6, .7, .9]), case(budget="0.299999999999999999999")
    )
    assert outside["affordable_sets"] == 3
    assert outside["task_optimum"] == .7


def test_feature_ties_distinguish_deterministic_and_task_favorable_choices():
    result = analysis.affordable_objective_gap(
        game([0, 1, 1, 1], [.5, .6, .9, .8]), case()
    )
    assert result["feature_best_mask"] == 1
    assert result["feature_ties"] == 3
    assert result["objective_gap"] == pytest.approx(.3)
    assert result["best_tie_gap"] == 0
    assert result["worst_tie_gap"] == pytest.approx(.3)


def test_best_tie_gap_remains_when_feature_optimum_excludes_task_optimum():
    result = analysis.affordable_objective_gap(
        game([0, 1, 1, .5], [.5, .6, .7, .9]), case()
    )
    assert result["best_tie_gap"] == pytest.approx(.2)


def test_empty_affordable_set_keeps_known_fallback_accuracy():
    result = analysis.affordable_objective_gap(
        game([0, 1, 1, 2], [.5, .6, .7, .9]), case(budget="0")
    )
    assert result["affordable_sets"] == 1
    assert result["task_optimum"] == .5
    assert result["objective_gap"] == result["best_tie_gap"] == 0


def test_family_weight_is_preserved_when_nested_case_counts_differ():
    rows = [dict(dataset_family="one", platform="p", price_mode="m", gap=0.1)]
    rows += [dict(dataset_family="two", platform="p", price_mode="m", gap=0.9)] * 20
    assert analysis.summarize(rows, "gap")["mean"] == pytest.approx(.5)


def test_exact_family_resampling_retains_family_as_unit():
    result = analysis.family_sensitivity([0, 1])
    assert result["exact_bootstrap_draws"] == 4
    assert result["leave_one_family_out_range"] == [0, 1]
    assert result["family_resampling_percentile95"] == pytest.approx([.0375, .9625])


@pytest.mark.parametrize("bad", [
    game([0, 1], [.5, .6]),
    game([0, 1, 1, 2], [.5, float("nan"), .7, .9]),
    game([0, 1, 1, 2], [.5, 1.1, .7, .9]),
])
def test_incomplete_or_invalid_task_tables_fail(bad):
    with pytest.raises(ValueError):
        analysis.affordable_objective_gap(bad, case())
