from __future__ import annotations

import math

import pytest

from datavalor.core import DataProduct, DataReference, DataScope, RunContext, TaskContext
from datavalor.data_value import ContributionRequest, ValuationTarget


def _api():
    import datavalor.data_value as data_value

    names = (
        "DVRLValueAdapter",
        "DatasetCartographyValuator",
        "ExpectedValueOfInformationValuator",
        "InfluenceFunctionValuator",
        "KNNShapleyValuator",
        "ResearchMethodFamily",
        "TracInValuator",
        "get_research_method_card",
        "get_research_method_card_for_component",
        "list_research_method_cards",
    )
    try:
        return {name: getattr(data_value, name) for name in names}
    except AttributeError:
        pytest.fail("paper-level research valuation methods are not implemented")


def _request(unit_ids=("a", "b"), options=None):
    product = DataProduct(
        "research-product",
        "Research product",
        DataReference("memory://research", "records"),
        "owner",
    )
    units = tuple(
        ValuationTarget(unit_id, product.product_id, DataScope.SAMPLE) for unit_id in unit_ids
    )
    return ContributionRequest(
        product,
        units,
        TaskContext("research-task", "measure validation contribution"),
        options or {},
    )


def _values(report):
    return {item.target_id: item.value for item in report.contributions}


def test_research_catalog_covers_each_method_family_with_complete_method_cards():
    api = _api()
    cards = api["list_research_method_cards"]()
    families = {card.family.value for card in cards}

    assert {
        "shapley",
        "influence_function",
        "gradient",
        "data_deletion",
        "training_dynamics",
        "information_value",
        "surrogate_model",
    } <= families
    assert {card.method_id for card in cards} >= {
        "data_shapley_exact",
        "tmc_shapley",
        "knn_shapley",
        "influence_functions",
        "tracin_cp",
        "leave_one_out_retraining",
        "dataset_cartography",
        "expected_value_sample_information",
        "dvrl",
    }
    for card in cards:
        assert card.paper_title
        assert card.paper_url.startswith("https://")
        assert card.input_requirements
        assert card.time_complexity and card.space_complexity
        assert card.applicability
        assert card.output_semantics
        assert card.consistency_checks
        assert card.implementation in {"native", "native_adapter", "existing_native"}

    tracin = api["get_research_method_card"]("tracin_cp")
    assert tracin.year == 2020
    assert "checkpoint" in " ".join(item.name for item in tracin.input_requirements)
    assert tracin.repository_url.startswith("https://github.com/")
    deletion = api["get_research_method_card_for_component"](
        "contribution.leave_one_out"
    )
    assert deletion.method_id == "leave_one_out_retraining"
    assert all(card.component_name.startswith("contribution.") for card in cards)


def test_knn_shapley_matches_the_exact_recursive_formula():
    api = _api()
    request = _request(
        ("a", "b", "c"),
        {
            "k": 1,
            "validation_neighbors": (
                {
                    "label": 1,
                    "neighbors": (
                        {"target_id": "a", "label": 1, "distance": 0.1},
                        {"target_id": "b", "label": 0, "distance": 0.2},
                        {"target_id": "c", "label": 1, "distance": 0.3},
                    ),
                },
            ),
        },
    )

    report = api["KNNShapleyValuator"]().value_contributions(
        request, utility=None, context=RunContext("knn-shapley")
    )

    assert _values(report) == pytest.approx({"a": 5 / 6, "b": -1 / 6, "c": 1 / 3})
    assert sum(_values(report).values()) == pytest.approx(1.0)
    assert report.method == "knn_shapley"
    assert report.diagnostics["research_method_id"] == "knn_shapley"


def test_influence_function_uses_precomputed_inverse_hessian_vector_product():
    api = _api()
    request = _request(
        ("a", "b", "dummy"),
        {
            "train_gradients": {"a": (1.0, 0.0), "b": (0.0, 2.0), "dummy": (0.0, 0.0)},
            "inverse_hvp": (2.0, 3.0),
            "train_size": 2,
        },
    )

    report = api["InfluenceFunctionValuator"]().value_contributions(
        request, utility=None, context=RunContext("influence")
    )

    assert _values(report) == pytest.approx({"a": 1.0, "b": 3.0, "dummy": 0.0})
    assert report.contributions[0].unit == "validation_loss_avoided"
    assert report.diagnostics["input_mode"] == "inverse_hvp"


def test_tracin_is_additive_across_checkpoints_and_preserves_harmful_signs():
    api = _api()
    request = _request(
        options={
            "checkpoints": (
                {
                    "checkpoint_id": "step-10",
                    "learning_rate": 0.1,
                    "validation_gradient": (1.0, 2.0),
                    "train_gradients": {"a": (2.0, 1.0), "b": (-1.0, 0.0)},
                },
                {
                    "checkpoint_id": "step-20",
                    "learning_rate": 0.2,
                    "validation_gradient": (0.0, 1.0),
                    "train_gradients": {"a": (1.0, 3.0), "b": (0.0, 2.0)},
                },
            )
        }
    )

    report = api["TracInValuator"]().value_contributions(
        request, utility=None, context=RunContext("tracin")
    )

    assert _values(report) == pytest.approx({"a": 1.0, "b": 0.3})
    assert report.contributions[0].components == pytest.approx(
        {"step-10": 0.4, "step-20": 0.6}
    )
    assert report.diagnostics["checkpoints"] == 2


def test_dataset_cartography_reproduces_confidence_variability_and_correctness():
    api = _api()
    request = _request(
        options={
            "confidence_trajectories": {"a": (0.9, 0.8, 0.7), "b": (0.45, 0.55, 0.5)},
            "correctness_trajectories": {"a": (1, 1, 1), "b": (0, 1, 0)},
        }
    )

    report = api["DatasetCartographyValuator"]().value_contributions(
        request, utility=None, context=RunContext("cartography")
    )
    by_id = {item.target_id: item for item in report.contributions}

    assert by_id["a"].value == pytest.approx(0.8)
    assert by_id["a"].components["variability"] == pytest.approx(
        math.sqrt(2 / 300)
    )
    assert by_id["a"].components["correctness"] == pytest.approx(1.0)
    assert by_id["b"].components["correctness"] == pytest.approx(1 / 3)
    assert by_id["a"].unit == "mean_true_class_confidence"


def test_expected_value_of_sample_information_is_nonnegative_and_zero_when_uninformative():
    api = _api()
    request = _request(
        ("informative", "uninformative"),
        {
            "prior": {"good": 0.5, "bad": 0.5},
            "decision_utilities": {
                "launch": {"good": 10.0, "bad": -10.0},
                "wait": {"good": 0.0, "bad": 0.0},
            },
            "signal_likelihoods": {
                "informative": {
                    "positive": {"good": 0.8, "bad": 0.2},
                    "negative": {"good": 0.2, "bad": 0.8},
                },
                "uninformative": {
                    "positive": {"good": 0.5, "bad": 0.5},
                    "negative": {"good": 0.5, "bad": 0.5},
                },
            },
        },
    )

    report = api["ExpectedValueOfInformationValuator"]().value_contributions(
        request, utility=None, context=RunContext("evsi")
    )

    assert _values(report) == pytest.approx({"informative": 3.0, "uninformative": 0.0})
    assert all(value >= 0 for value in _values(report).values())
    assert report.diagnostics["baseline_expected_utility"] == pytest.approx(0.0)


def test_dvrl_adapter_preserves_learned_dve_selection_probabilities():
    api = _api()
    request = _request(
        options={
            "selection_probabilities": {"a": 0.9, "b": 0.1},
            "validation_reward": 0.73,
            "model_ref": "model://dvrl/run-42",
        }
    )

    report = api["DVRLValueAdapter"]().value_contributions(
        request, utility=None, context=RunContext("dvrl")
    )

    assert _values(report) == {"a": 0.9, "b": 0.1}
    assert report.contributions[0].unit == "selection_probability"
    assert report.diagnostics["model_ref"] == "model://dvrl/run-42"
    assert report.diagnostics["validation_reward"] == pytest.approx(0.73)


@pytest.mark.parametrize(
    ("method_name", "options", "message"),
    (
        (
            "InfluenceFunctionValuator",
            {
                "train_gradients": {"a": (1.0,), "b": (0.0, 0.0)},
                "inverse_hvp": (1.0, 2.0),
            },
            "gradient dimension",
        ),
        (
            "DVRLValueAdapter",
            {"selection_probabilities": {"a": 1.2, "b": 0.0}},
            "between 0 and 1",
        ),
        (
            "DVRLValueAdapter",
            {"selection_probabilities": {"a": 0.8, "b": 0.2}},
            "model_ref",
        ),
    ),
)
def test_signal_based_methods_fail_closed_on_inconsistent_inputs(method_name, options, message):
    api = _api()
    with pytest.raises(ValueError, match=message):
        api[method_name]().value_contributions(
            _request(options=options),
            utility=None,
            context=RunContext("invalid-research-input"),
        )
