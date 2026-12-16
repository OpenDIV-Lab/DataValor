from __future__ import annotations

import pytest

from datavalor.data_value import ContributionReport, ValuationMode, ValuationReport, ValueEstimate


def _api():
    import datavalor.data_value as data_value

    names = (
        "ReliabilityLevel",
        "UncertaintyThresholds",
        "ValuationUncertaintyAnalyzer",
        "ValuationUncertaintyEvidence",
        "attach_valuation_uncertainty",
    )
    try:
        return {name: getattr(data_value, name) for name in names}
    except AttributeError:
        pytest.fail("the unified valuation uncertainty layer is not implemented")


def _contribution(values, *, method="method", unit="utility"):
    return ContributionReport(
        "product",
        method,
        tuple(ValueEstimate(target_id, value, unit) for target_id, value in values.items()),
        converged=True,
    )


def _valuation(values, *, method="valuation.method", unit="monetary"):
    return ValuationReport(
        "product",
        method,
        ValuationMode.TASK_SPECIFIC,
        tuple(
            ValueEstimate(target_id, value, unit, "CNY" if unit == "monetary" else None)
            for target_id, value in values.items()
        ),
        task_id="task",
        converged=True,
    )


def _stable_evidence(api, point_report):
    values = {item.target_id: item.value for item in point_report.contributions}
    bootstrap = tuple(_contribution(values, method=point_report.method) for _ in range(5))
    return api["ValuationUncertaintyEvidence"](
        point_report,
        bootstrap_reports=bootstrap,
        perturbation_reports={"label_noise_1pct": _contribution(values)},
        hyperparameter_reports={"regularization_0.1": _contribution(values)},
        transfer_reports={"task-b": _contribution(values)},
        confidence_level=0.8,
        top_k=1,
        thresholds=api["UncertaintyThresholds"](minimum_bootstrap_samples=5),
    )


def test_percentile_intervals_and_attachment_keep_the_point_estimate_visible():
    api = _api()
    point = _contribution({"a": 10.0, "b": 5.0})
    bootstrap = tuple(
        _contribution({"a": a, "b": b})
        for a, b in ((8, 4), (9, 4.5), (10, 5), (11, 5.5), (12, 6))
    )
    evidence = api["ValuationUncertaintyEvidence"](
        point,
        bootstrap_reports=bootstrap,
        perturbation_reports={"small_noise": _contribution({"a": 10, "b": 5})},
        hyperparameter_reports={"nearby": _contribution({"a": 10, "b": 5})},
        transfer_reports={"related_task": _contribution({"a": 10, "b": 5})},
        confidence_level=0.8,
        top_k=1,
        thresholds=api["UncertaintyThresholds"](minimum_bootstrap_samples=5),
    )

    uncertainty = api["ValuationUncertaintyAnalyzer"]().analyze(evidence)
    by_id = {item.target_id: item for item in uncertainty.estimates}

    assert by_id["a"].point_estimate == 10.0
    assert by_id["a"].lower == pytest.approx(8.4)
    assert by_id["a"].upper == pytest.approx(11.6)
    assert by_id["a"].standard_error == pytest.approx(2.5**0.5)
    assert by_id["a"].sign_stability == 1.0
    assert uncertainty.reliability_level is api["ReliabilityLevel"].HIGH

    attached = api["attach_valuation_uncertainty"](point, uncertainty)
    attached_a = {item.target_id: item for item in attached.contributions}["a"]
    assert attached_a.value == 10.0
    assert attached_a.uncertainty["lower"] == pytest.approx(8.4)
    assert attached_a.uncertainty["upper"] == pytest.approx(11.6)
    assert attached_a.uncertainty["confidence_level"] == 0.8
    assert attached.diagnostics["uncertainty"]["reliability_level"] == "high"


def test_ranking_and_each_sensitivity_dimension_are_reported_separately():
    api = _api()
    point = _contribution({"a": 3.0, "b": 2.0, "c": 1.0})
    evidence = api["ValuationUncertaintyEvidence"](
        point,
        bootstrap_reports=(
            _contribution({"a": 3, "b": 2, "c": 1}),
            _contribution({"a": 4, "b": 2, "c": 0}),
            _contribution({"a": 1, "b": 2, "c": 3}),
        ),
        perturbation_reports={
            "feature_noise": _contribution({"a": 1.5, "b": 2, "c": 1})
        },
        hyperparameter_reports={
            "strong_regularization": _contribution({"a": 3, "b": 0.5, "c": 1})
        },
        transfer_reports={"opposite_task": _contribution({"a": 1, "b": 2, "c": 3})},
        top_k=1,
        thresholds=api["UncertaintyThresholds"](minimum_bootstrap_samples=3),
    )

    result = api["ValuationUncertaintyAnalyzer"]().analyze(evidence)

    assert result.ranking.bootstrap_spearman_mean == pytest.approx(1 / 3)
    assert result.ranking.bootstrap_top_k_overlap_mean == pytest.approx(2 / 3)
    assert result.perturbation.worst_case == "feature_noise"
    assert result.perturbation.max_relative_shift == pytest.approx(0.5)
    assert result.hyperparameter.worst_case == "strong_regularization"
    assert result.hyperparameter.max_relative_shift == pytest.approx(0.75)
    assert result.transfer.mean_spearman == pytest.approx(-1.0)


def test_unstable_or_missing_evidence_produces_machine_readable_failure_conditions():
    api = _api()
    point = _contribution({"a": 1.0, "b": -1.0})
    evidence = api["ValuationUncertaintyEvidence"](
        point,
        bootstrap_reports=(
            _contribution({"a": -2, "b": 2}),
            _contribution({"a": 3, "b": -3}),
        ),
        perturbation_reports={},
        hyperparameter_reports={},
        transfer_reports={},
        thresholds=api["UncertaintyThresholds"](minimum_bootstrap_samples=5),
    )

    result = api["ValuationUncertaintyAnalyzer"]().analyze(evidence)
    codes = {item.code for item in result.failure_conditions}

    assert {
        "bootstrap_samples_insufficient",
        "bootstrap_sign_instability",
        "perturbation_not_assessed",
        "hyperparameter_not_assessed",
        "transfer_not_assessed",
    } <= codes
    assert result.reliability_level is api["ReliabilityLevel"].INSUFFICIENT
    assert 0 <= result.reliability_score <= 1


def test_ordinary_valuation_reports_receive_the_same_uncertainty_contract():
    api = _api()
    point = _valuation({"dataset": 100.0})
    evidence = api["ValuationUncertaintyEvidence"](
        point,
        bootstrap_reports=tuple(
            _valuation({"dataset": value}) for value in (90, 95, 100, 105, 110)
        ),
        perturbation_reports={"missingness": _valuation({"dataset": 95})},
        hyperparameter_reports={"risk_weight": _valuation({"dataset": 105})},
        transfer_reports={"forecasting": _valuation({"dataset": 98})},
        thresholds=api["UncertaintyThresholds"](minimum_bootstrap_samples=5),
    )

    uncertainty = api["ValuationUncertaintyAnalyzer"]().analyze(evidence)
    attached = api["attach_valuation_uncertainty"](point, uncertainty)

    assert attached.estimates[0].value == 100.0
    assert attached.estimates[0].currency == "CNY"
    assert attached.estimates[0].uncertainty["standard_error"] > 0
    assert attached.diagnostics["uncertainty"]["point_method"] == "valuation.method"


def test_uncertainty_analysis_rejects_mismatched_targets_and_nonfinite_values():
    api = _api()
    analyzer = api["ValuationUncertaintyAnalyzer"]()

    with pytest.raises(ValueError, match="same target IDs"):
        analyzer.analyze(
            api["ValuationUncertaintyEvidence"](
                _contribution({"a": 1}),
                bootstrap_reports=(_contribution({"b": 1}),),
            )
        )
    with pytest.raises(ValueError, match="finite"):
        analyzer.analyze(
            api["ValuationUncertaintyEvidence"](
                _contribution({"a": 1}),
                bootstrap_reports=(_contribution({"a": float("nan")}),),
            )
        )
