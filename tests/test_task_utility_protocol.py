from __future__ import annotations

from dataclasses import replace

import pytest

from datavalor.core import DataProduct, DataReference, DataScope, RunContext
from datavalor.data_value import (
    ContributionRequest,
    ExactShapleyValuator,
    LeaveOneOutValuator,
    ValuationTarget,
)


def _api():
    import datavalor.data_value as data_value

    names = (
        "ProtocolUtilityFunction",
        "TaskUtilityProtocol",
        "UtilityBaseline",
        "UtilityCounterfactual",
        "UtilityDataSplit",
        "UtilityMetricDirection",
        "UtilityMetricSpec",
        "UtilitySplitRole",
        "UtilityTaskType",
        "compare_contribution_reports",
        "value_contributions_under_protocol",
    )
    try:
        return {name: getattr(data_value, name) for name in names}
    except AttributeError:
        pytest.fail("the standardized task utility protocol is not implemented")


def _product() -> DataProduct:
    return DataProduct(
        "utility-data",
        "Utility data",
        DataReference("memory://utility-data", "records"),
        "owner",
    )


def _protocol(api, *, protocol_id="protocol-1", task_type="classification", metrics=None):
    uses_default_metrics = metrics is None
    metric_specs = metrics or (
        api["UtilityMetricSpec"](
            "quality",
            api["UtilityMetricDirection"].HIGHER_IS_BETTER,
            lower_bound=0,
            upper_bound=1,
            weight=0.6,
        ),
        api["UtilityMetricSpec"](
            "cost",
            api["UtilityMetricDirection"].LOWER_IS_BETTER,
            lower_bound=0,
            upper_bound=100,
            weight=0.4,
            unit="ms",
        ),
    )
    if uses_default_metrics:
        baseline_values = {"quality": 0.5, "cost": 80.0}
        counterfactual_values = {"quality": 0.7, "cost": 40.0}
    else:
        baseline_values = {
            metric.name: (
                metric.upper_bound
                if metric.direction is api["UtilityMetricDirection"].LOWER_IS_BETTER
                else metric.lower_bound
            )
            for metric in metric_specs
        }
        counterfactual_values = {
            metric.name: (metric.lower_bound + metric.upper_bound) / 2
            for metric in metric_specs
        }
    return api["TaskUtilityProtocol"](
        protocol_id=protocol_id,
        task_id=f"task-{protocol_id}",
        task_type=task_type,
        objective="measure downstream utility",
        metrics=metric_specs,
        primary_metric=metric_specs[0].name,
        train_split=api["UtilityDataSplit"](
            "train-v1",
            api["UtilitySplitRole"].TRAIN,
            data=DataReference("memory://train", "records", checksum="train-sha"),
        ),
        validation_split=api["UtilityDataSplit"](
            "validation-v1",
            api["UtilitySplitRole"].VALIDATION,
            data=DataReference("memory://validation", "records", checksum="validation-sha"),
        ),
        baseline=api["UtilityBaseline"](
            "baseline-model",
            description="incumbent trained without candidate data",
            metric_values=baseline_values,
            model_ref="model://incumbent/v3",
        ),
        counterfactuals=(
            api["UtilityCounterfactual"](
                "without-premium-source",
                intervention="remove the premium source and retrain",
                metric_values=counterfactual_values,
            ),
        ),
    )


def test_protocol_represents_all_task_families_and_auditable_conditions():
    api = _api()
    expected = {
        "classification",
        "regression",
        "ranking",
        "generation",
        "retrieval",
        "prediction",
        "decision_optimization",
        "business_value",
    }

    protocols = tuple(
        _protocol(api, protocol_id=f"protocol-{task_type}", task_type=task_type)
        for task_type in expected
    )

    assert {protocol.task_type.value for protocol in protocols} == expected
    manifest = protocols[0].to_manifest()
    assert manifest["train_split"]["data"]["checksum"] == "train-sha"
    assert manifest["validation_split"]["split_id"] == "validation-v1"
    assert manifest["baseline"]["model_ref"] == "model://incumbent/v3"
    assert manifest["counterfactuals"][0]["intervention"] == (
        "remove the premium source and retrain"
    )
    context = protocols[0].as_task_context()
    assert context.utility_metric == "quality"
    assert context.metadata["utility_protocol_id"] == protocols[0].protocol_id


def test_protocol_normalizes_metrics_and_reports_baseline_and_counterfactual_gain():
    api = _api()
    protocol = _protocol(api)

    def evaluator(_product, selection, _protocol, _context):
        by_size = {
            0: {"quality": 0.5, "cost": 80.0},
            1: {"quality": 0.7, "cost": 50.0},
            2: {"quality": 0.9, "cost": 20.0},
        }
        return by_size[min(len(selection), 2)]

    utility = api["ProtocolUtilityFunction"](protocol, evaluator, method_name="model-eval")
    report = utility.evaluate(_product(), ("a", "b"), RunContext("utility-run"))

    assert report.metric_values == {"quality": 0.9, "cost": 20.0}
    assert report.normalized_metrics == pytest.approx({"quality": 0.9, "cost": 0.8})
    assert report.standardized_utility == pytest.approx(0.86)
    assert report.baseline_utility == pytest.approx(0.38)
    assert report.utility_gain == pytest.approx(0.48)
    assert report.counterfactual_utilities == pytest.approx(
        {"without-premium-source": 0.66}
    )
    assert report.train_split_id == "train-v1"
    assert report.validation_split_id == "validation-v1"


def test_protocol_rejects_incomplete_metrics_out_of_range_values_and_wrong_task():
    api = _api()
    protocol = _protocol(api)
    product = _product()
    context = RunContext("invalid-utility")

    missing = api["ProtocolUtilityFunction"](
        protocol,
        lambda *_args: {"quality": 0.8},
    )
    with pytest.raises(ValueError, match="missing declared utility metrics: cost"):
        missing.score(product, ("a",), protocol.as_task_context(), context)

    outside = api["ProtocolUtilityFunction"](
        protocol,
        lambda *_args: {"quality": 1.2, "cost": 20.0},
    )
    with pytest.raises(ValueError, match="quality must be within"):
        outside.score(product, ("a",), protocol.as_task_context(), context)

    wrong_task = protocol.as_task_context()
    wrong_task = type(wrong_task)("another-task", wrong_task.objective)
    valid = api["ProtocolUtilityFunction"](
        protocol,
        lambda *_args: {"quality": 0.8, "cost": 20.0},
    )
    with pytest.raises(ValueError, match="does not match protocol task"):
        valid.score(product, ("a",), wrong_task, context)


def test_protocol_validates_reference_metrics_when_the_protocol_is_defined():
    api = _api()
    protocol = _protocol(api)

    with pytest.raises(ValueError, match="quality must be within"):
        replace(
            protocol,
            baseline=api["UtilityBaseline"](
                "invalid-baseline",
                description="invalid reference result",
                metric_values={"quality": 1.2, "cost": 20.0},
            ),
        )

    with pytest.raises(ValueError, match="cost must be within"):
        replace(
            protocol,
            counterfactuals=(
                api["UtilityCounterfactual"](
                    "invalid-counterfactual",
                    intervention="set an impossible latency",
                    metric_values={"quality": 0.8, "cost": -1.0},
                ),
            ),
        )


def test_same_contribution_valuator_runs_across_task_families():
    api = _api()
    product = _product()
    units = tuple(
        ValuationTarget(unit_id, product.product_id, DataScope.SAMPLE)
        for unit_id in ("a", "b")
    )
    valuator = LeaveOneOutValuator()
    reports = []

    cases = (
        (
            "classification",
            api["UtilityMetricSpec"](
                "accuracy",
                api["UtilityMetricDirection"].HIGHER_IS_BETTER,
                lower_bound=0,
                upper_bound=1,
            ),
            lambda size: {"accuracy": size / 2},
        ),
        (
            "regression",
            api["UtilityMetricSpec"](
                "rmse",
                api["UtilityMetricDirection"].LOWER_IS_BETTER,
                lower_bound=0,
                upper_bound=10,
            ),
            lambda size: {"rmse": 10 - 4 * size},
        ),
    )
    for task_type, metric, evaluator in cases:
        protocol = _protocol(
            api,
            protocol_id=f"protocol-{task_type}",
            task_type=task_type,
            metrics=(metric,),
        )
        utility = api["ProtocolUtilityFunction"](
            protocol,
            lambda _product, selection, _protocol, _context, fn=evaluator: fn(len(selection)),
        )
        request = ContributionRequest(product, units, protocol.as_task_context())
        reports.append(
            api["value_contributions_under_protocol"](
                valuator,
                request,
                utility,
                RunContext(f"run-{task_type}"),
            )
        )

    assert [report.method for report in reports] == ["leave_one_out", "leave_one_out"]
    assert [report.diagnostics["task_type"] for report in reports] == [
        "classification",
        "regression",
    ]
    assert [sum(item.value for item in report.contributions) for report in reports] == (
        pytest.approx([1.0, 0.8])
    )


def test_comparison_uses_standardized_utility_and_exposes_efficiency_gap():
    api = _api()
    metric = api["UtilityMetricSpec"](
        "task_score",
        api["UtilityMetricDirection"].HIGHER_IS_BETTER,
        lower_bound=0,
        upper_bound=1,
    )
    protocol = _protocol(api, metrics=(metric,))
    utility = api["ProtocolUtilityFunction"](
        protocol,
        lambda _product, selection, _protocol, _context: {
            "task_score": (len(selection) / 2) ** 2
        },
    )
    product = _product()
    units = tuple(
        ValuationTarget(unit_id, product.product_id, DataScope.SAMPLE)
        for unit_id in ("a", "b")
    )
    request = ContributionRequest(product, units, protocol.as_task_context())
    context = RunContext("compare-methods")
    reports = tuple(
        api["value_contributions_under_protocol"](method, request, utility, context)
        for method in (LeaveOneOutValuator(), ExactShapleyValuator())
    )

    comparison = api["compare_contribution_reports"](
        reports,
        utility=utility,
        request=request,
        context=context,
    )

    assert comparison.utility_scale == (0.0, 1.0)
    assert comparison.game_utility_gain == pytest.approx(1.0)
    summaries = {item.method: item for item in comparison.methods}
    assert summaries["leave_one_out"].attributed_utility == pytest.approx(1.5)
    assert summaries["leave_one_out"].efficiency_gap == pytest.approx(0.5)
    assert summaries["shapley_exact"].attributed_utility == pytest.approx(1.0)
    assert summaries["shapley_exact"].efficiency_gap == pytest.approx(0.0)
    assert {row.protocol_id for row in comparison.rows} == {protocol.protocol_id}

    unlabelled = LeaveOneOutValuator().value_contributions(request, utility, context)
    with pytest.raises(ValueError, match="does not declare the utility protocol"):
        api["compare_contribution_reports"](
            (unlabelled,),
            utility=utility,
            request=request,
            context=context,
        )
