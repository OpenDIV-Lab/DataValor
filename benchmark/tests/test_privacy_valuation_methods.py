from __future__ import annotations

import math

import numpy as np
import pytest
from datamechbench.data import OwnerDataset
from datamechbench.data import make_real_valuation_cases
from datamechbench.models import ValuationCase
from datamechbench.models import ValuationOutput
from datamechbench.metrics import evaluate_valuation_metrics
from datamechbench.runner import build_registry


def _dataset() -> OwnerDataset:
    x_train = np.asarray([[1.0, 0.0], [0.9, 0.1], [0.0, 1.0], [0.1, 0.9]])
    y_train = np.asarray([0, 0, 1, 1])
    return OwnerDataset(
        dataset_id="privacy-tiny",
        source_shape=x_train.shape,
        train_indices=np.arange(4),
        validation_indices=np.arange(2),
        test_indices=np.arange(2),
        x_train=x_train,
        y_train=y_train,
        x_validation=np.asarray([[1.0, 0.0], [0.0, 1.0]]),
        y_validation=np.asarray([0, 1]),
        x_test=np.asarray([[1.0, 0.0], [0.0, 1.0]]),
        y_test=np.asarray([0, 1]),
        owner_rows={"a": (0, 1), "b": (2, 3)},
        noise_rates={"a": 0.0, "b": 0.0},
        dataset_hash="privacy-tiny-hash",
    )


def _case() -> ValuationCase:
    dataset = _dataset()
    return ValuationCase(
        case_id="privacy-tiny",
        owner_ids=dataset.owner_ids,
        utility=lambda coalition: dataset.utility_for_owners(coalition),
        case_type="real_owner_data",
        metadata={"owner_dataset": dataset, "benchmark_setting": "V-CONTRIBUTION"},
    )


def test_tnn_shapley_is_deterministic_and_aggregates_record_values_to_owners():
    method = build_registry().create("tnn_shapley", {"tau": -0.8})
    first = method.evaluate(_case(), seed=3)
    second = method.evaluate(_case(), seed=99)

    assert first.scores == second.scores
    assert set(first.scores) == {"a", "b"}
    assert first.scores["a"] == pytest.approx(first.scores["b"])
    assert first.diagnostics["paper_algorithm"] == "TNN-Shapley Section 4"
    assert first.diagnostics["privacy_guarantee"] == "none"


@pytest.mark.parametrize("method_id", ["dp_tnn_shapley", "dp_knn_shapley"])
def test_private_valuation_methods_are_seeded_and_emit_accounted_budget(method_id):
    params = {"epsilon": 3.0, "delta": 1e-5, "tau": -0.8, "k": 2}
    method = build_registry().create(method_id, params)
    first = method.evaluate(_case(), seed=7)
    repeated = method.evaluate(_case(), seed=7)
    other = method.evaluate(_case(), seed=8)

    assert first.scores == repeated.scores
    assert first.scores != other.scores
    assert all(math.isfinite(value) for value in first.scores.values())
    assert first.diagnostics["privacy_accountant"] == "exact_q1_gaussian_rdp"
    assert first.diagnostics["privacy_epsilon"] <= 3.0 + 1e-6
    assert first.diagnostics["privacy_delta"] == pytest.approx(1e-5)
    assert first.diagnostics["poisson_subsampling_q"] == 1.0
    assert first.diagnostics["validation_subsampling_q"] == 1.0
    assert first.diagnostics["noise_multiplier"] > 0


def test_dp_tnn_projects_noisy_counts_to_valid_domain_on_real_features():
    case = make_real_valuation_cases(seed=42)[0]
    output = build_registry().create(
        "dp_tnn_shapley", {"epsilon": 3.0, "delta": 1e-5, "tau": -0.4}
    ).evaluate(case, seed=1701)

    assert all(math.isfinite(value) and abs(value) < 100.0 for value in output.scores.values())
    assert output.diagnostics["noisy_count_projection"] == "[0,noisy_subset_size]"
    assert output.diagnostics["feature_transform"] == "standardize_then_l2_cosine"


def test_registry_provenance_marks_private_methods_as_paper_variants():
    specs = {spec.method_id: spec for spec in build_registry().specs("valuation")}
    for method_id in ("tnn_shapley", "dp_tnn_shapley", "dp_knn_shapley"):
        spec = specs[method_id]
        assert spec.reference_keys == ("privacy_friendly_data_valuation",)
        assert spec.supported_case_types == frozenset({"real_owner_data"})
    assert specs["tnn_shapley"].provenance_kind == "paper_exact"
    assert specs["dp_tnn_shapley"].provenance_kind == "paper_variant"


def test_noise_robustness_metric_compares_to_clean_values_not_noisy_shapley():
    case = ValuationCase(
        case_id="noise",
        owner_ids=("a", "b", "c"),
        utility=lambda coalition: 0.0,
        case_type="analytic",
        metadata={"clean_reference_scores": {"a": 1.0, "b": 2.0, "c": 3.0}},
    )
    robust = ValuationOutput({"a": 0.8, "b": 2.1, "c": 2.9})
    inverted_oracle = ValuationOutput({"a": 3.0, "b": 2.0, "c": 1.0})

    metrics = evaluate_valuation_metrics(case, robust, oracle_output=inverted_oracle)

    assert metrics["noise_clean_rank_correlation"].value == pytest.approx(1.0)
    assert metrics["score_spearman"].value == pytest.approx(-1.0)
