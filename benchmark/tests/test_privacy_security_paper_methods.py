from __future__ import annotations

from datamechbench.models import ValuationCase, ValuationOutput
from datamechbench.metrics import evaluate_valuation_metrics
from datamechbench.runner import build_registry
from datamechbench.settings.privacy_security import make_deletion_risk_cases


def _additive_case() -> ValuationCase:
    weights = {"a": 1.0, "b": 2.0, "c": 4.0}
    return ValuationCase(
        case_id="paper-additive",
        owner_ids=tuple(weights),
        utility=lambda coalition: sum(weights[item] for item in set(coalition)),
        case_type="deletion_risk",
        metadata={
            "benchmark_setting": "V-DELETION-RISK",
            "stay_probabilities": {"a": 0.5, "b": 0.75, "c": 1.0},
        },
    )


def test_weighted_banzhaf_recovers_additive_values() -> None:
    output = build_registry().create("weighted_banzhaf", {"inclusion_probability": 0.2}).evaluate(
        _additive_case(), 0
    )

    assert output.scores == {"a": 1.0, "b": 2.0, "c": 4.0}
    assert output.diagnostics["paper_algorithm"] == "Weighted Banzhaf exact semivalue"


def test_derdava_discounts_value_by_owner_survival_probability() -> None:
    output = build_registry().create("derdava_shapley", {}).evaluate(_additive_case(), 0)

    assert output.scores == {"a": 0.5, "b": 1.5, "c": 4.0}
    assert output.diagnostics["deletion_model"] == "independent_bernoulli"


def test_risk_derdava_alpha_one_matches_derdava() -> None:
    registry = build_registry()
    ordinary = registry.create("derdava_banzhaf", {}).evaluate(_additive_case(), 0)
    risk = registry.create("risk_derdava_banzhaf", {"risk_alpha": 1.0}).evaluate(
        _additive_case(), 0
    )

    assert risk.scores == ordinary.scores
    assert risk.diagnostics["risk_alpha"] == 1.0


def test_layered_dp_shapley_is_seeded_and_declares_budget() -> None:
    method = build_registry().create(
        "layered_dp_shapley", {"epsilon": 2.0, "delta": 0.0, "sensitivity": 1.0}
    )
    first = method.evaluate(_additive_case(), 11)
    repeated = method.evaluate(_additive_case(), 11)
    other = method.evaluate(_additive_case(), 12)

    assert first.scores == repeated.scores
    assert first.scores != other.scores
    assert first.diagnostics["requested_epsilon"] == 2.0
    assert first.diagnostics["privacy_accountant"] == "unverified_external_sensitivity"
    assert "privacy_epsilon" not in first.diagnostics


def test_deletion_cases_expose_tail_target_and_metrics() -> None:
    case = make_deletion_risk_cases()[0]
    output = build_registry().create("risk_derdava_shapley", {"risk_alpha": 0.25}).evaluate(
        case, 0
    )
    metrics = evaluate_valuation_metrics(case, output)

    assert case.metadata["benchmark_setting"] == "V-DELETION-RISK"
    assert case.metadata["threat_model_id"] == "stochastic-owner-deletion"
    assert metrics["post_deletion_expected_utility_ratio"].applicable
    assert metrics["post_deletion_tail_utility_ratio"].applicable
    assert 0.0 <= metrics["post_deletion_tail_utility_ratio"].value <= 1.0


def test_deletion_oracle_uses_full_synergistic_coalition_utility() -> None:
    owners = ("a", "b", "c")

    def utility(coalition):
        members = set(coalition)
        return 10.0 if {"a", "b"} <= members else float(len(members))

    case = ValuationCase(
        case_id="synergy-oracle",
        owner_ids=owners,
        utility=utility,
        case_type="deletion_risk",
        metadata={
            "benchmark_setting": "V-DELETION-RISK",
            "stay_probabilities": {owner: 1.0 for owner in owners},
            "deletion_tail_alpha": 0.25,
            "deletion_selection_k": 2,
        },
    )
    output = ValuationOutput(scores={"a": 2.0, "b": 1.0, "c": 3.0})
    metrics = evaluate_valuation_metrics(case, output)

    assert metrics["post_deletion_expected_utility_ratio"].value == 0.2
    assert metrics["post_deletion_tail_utility_ratio"].value == 0.2


def test_nonpositive_deletion_oracle_is_not_reported_as_perfect() -> None:
    owners = ("a", "b")
    case = ValuationCase(
        case_id="zero-oracle",
        owner_ids=owners,
        utility=lambda coalition: 0.0,
        case_type="deletion_risk",
        metadata={
            "benchmark_setting": "V-DELETION-RISK",
            "stay_probabilities": {owner: 1.0 for owner in owners},
            "deletion_tail_alpha": 0.25,
            "deletion_selection_k": 1,
        },
    )
    metrics = evaluate_valuation_metrics(
        case, ValuationOutput(scores={"a": 1.0, "b": 0.0})
    )

    assert not metrics["post_deletion_expected_utility_ratio"].applicable
    assert not metrics["post_deletion_tail_utility_ratio"].applicable
