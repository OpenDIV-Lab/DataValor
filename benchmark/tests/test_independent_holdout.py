"""Selection/test separation and signed held-out comparison checks."""

import importlib.util
from pathlib import Path

import numpy as np
import pytest

spec = importlib.util.spec_from_file_location(
    "independent_holdout", Path(__file__).resolve().parents[1] / "scripts/independent_holdout.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_test_set_reversal_keeps_negative_gap_and_frozen_masks():
    plan = module.select_masks([0, 0.8, 1, 1.1], [0.5, 0.9, 0.6, 0.7], ["1", "1"], "1")
    assert plan["validation_mask"] == 1 and plan["feature_mask"] == 2
    evaluation = module.evaluate_masks(plan, [0.5, 0.4, 0.9, 0.95], ["1", "1"], "1")
    assert evaluation["independent_gap"] == pytest.approx(-0.5)
    assert evaluation["retrospective_gap"] == 0
    assert evaluation["hindsight_selection_uplift"] == pytest.approx(0.5)
    changed = module.evaluate_masks(plan, [0.5, 0.95, 0.4, 0.9], ["1", "1"], "1")
    assert changed["independent_gap"] == pytest.approx(0.55)
    assert plan["validation_mask"] == 1 and plan["feature_mask"] == 2


def test_feature_tie_uses_validation_without_test_selection():
    plan = module.select_masks([0, 1, 1, 1], [0.5, 0.6, 0.9, 0.8], [".1", ".2"], ".3")
    assert plan["feature_mask"] == 1
    assert plan["feature_validation_mask"] == 2
    evaluation = module.evaluate_masks(plan, [0.5, 0.95, 0.6, 0.7], [".1", ".2"], ".3")
    assert evaluation["independent_gap"] == pytest.approx(-0.35)
    assert evaluation["independent_tie_gap"] == 0


def test_affordable_decimal_boundary():
    assert module.affordable_masks([".1", ".2"], ".3") == [0, 1, 2, 3]
    assert module.affordable_masks([".1", ".2"], ".299999999999999999") == [0, 1, 2]


def test_test_table_cannot_enter_selection_api():
    with pytest.raises(TypeError):
        module.select_masks([0, 1], [0.5, 0.6], ["1"], "1", test=[0.5, 0.9])


def test_empty_selection_and_single_class_predictors():
    config = {"logistic_max_iter": 100, "forest_trees": 2, "forest_max_depth": 2}
    v, pred, cost = module.fit_subset_bank(
        np.array([[0.0], [1.0], [2.0], [3.0]]),
        np.array([0, 0, 1, 1]),
        np.array([[0.5], [2.5]]),
        np.array([0, 1]),
        np.array([[0.4], [2.4]]),
        {"a": (0, 1), "b": (2, 3)},
        "logistic",
        9,
        config,
    )
    assert v[0] == 0.5 and (pred[0] == -1).all()
    assert (pred[1] == 0).all() and (pred[2] == 1).all()
    assert cost["model_fits"] == 1


def test_hindsight_identity_and_tie_break():
    plan = module.select_masks([0, 1, 1, 2], [0.5, 0.8, 0.8, 0.7], ["1", "1"], "1")
    assert plan["validation_mask"] == 1
    out = module.evaluate_masks(plan, [0.5, 0.6, 0.9, 0.8], ["1", "1"], "1")
    assert out["retrospective_gap"] == pytest.approx(
        out["independent_gap"] + out["hindsight_selection_uplift"]
    )


@pytest.mark.parametrize("costs,budget", [(["NaN"], "1"), (["-1"], "1"), (["1"], "Infinity")])
def test_invalid_economic_domain(costs, budget):
    with pytest.raises(ValueError):
        module.affordable_masks(costs, budget)


def test_summary_keeps_signed_results_and_is_json_serializable():
    import json

    rows = []
    for family, gap in [("one", 0.1), ("two", -0.05)]:
        for seed in [1, 2]:
            rows.append(
                dict(
                    dataset_family=family,
                    platform="p",
                    price_mode="m",
                    model="logistic",
                    partition="iid",
                    split_seed=seed,
                    independent_gap=gap,
                    independent_tie_gap=gap,
                    retrospective_gap=0.2,
                    hindsight_selection_uplift=0.2 - gap,
                )
            )
    config = dict(
        study_id="toy",
        models=["logistic"],
        owner_partitions=["iid"],
        dataset_families=["one", "two"],
        split_seeds=[1, 2],
        bootstrap_seed=7,
        bootstrap_repetitions=100,
        inference="finite",
        estimands="signed",
    )
    result = module._summary(rows, config)
    assert result["conditions"][0]["means"]["independent_gap"] == pytest.approx(0.025)
    assert result["conditions"][0]["positive_cases"] == 2
    assert result["conditions"][0]["negative_cases"] == 2
    assert json.loads(json.dumps(result))["case_count"] == 4
