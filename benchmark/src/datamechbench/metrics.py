"""Capability-routed metric records shared by benchmark reports."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from itertools import combinations
from typing import Any, Iterable, Mapping

import numpy as np
from scipy.stats import kendalltau, spearmanr
from sklearn.metrics import average_precision_score, f1_score, roc_auc_score

from .adversarial_audit import (
    AuditValue,
    audit_procurement_reports,
    audit_trading_reports,
)
from .data import OwnerDataset
from .market_contract import (
    payment_totals,
    procurement_payment_complete,
    trading_payment_complete,
    validate_market_structure,
)
from .mechanism_bridge import bridge_valuation_scores
from .models import (
    MarketOutcome,
    MethodSpec,
    ProcurementCase,
    ProcurementInput,
    TradeCase,
    ValuationCase,
    ValuationOutput,
)
from .properties import (
    dummy_violation,
    efficiency_residual,
    least_core_max_violation,
    symmetry_gap,
)
from .settings.valuation_mechanisms import ValuationMechanismSetting


@dataclass(frozen=True)
class MetricValue:
    value: Any = None
    applicable: bool = True
    reason: str | None = None

    @classmethod
    def na(cls, reason: str) -> "MetricValue":
        return cls(value=None, applicable=False, reason=reason)

    def to_dict(self) -> dict[str, Any]:
        return {"value": self.value, "applicable": self.applicable, "reason": self.reason}


def _audit_metric(value: AuditValue) -> MetricValue:
    return MetricValue(value.value) if value.reason is None else MetricValue.na(value.reason)


def _ordered_scores(case: ValuationCase, output: ValuationOutput) -> list[float]:
    return [float(output.scores[owner]) for owner in case.owner_ids]


def _stability(
    case: ValuationCase,
    output: ValuationOutput,
    peers: Iterable[object],
) -> MetricValue:
    comparable = [output]
    for peer in peers:
        if isinstance(peer, ValuationOutput) and set(peer.scores) == set(case.owner_ids):
            comparable.append(peer)
    if len(comparable) < 2:
        return MetricValue.na("missing_peer_outputs")
    vectors = [_ordered_scores(case, item) for item in comparable]
    correlations = [
        float(kendalltau(left, right).statistic) for left, right in combinations(vectors, 2)
    ]
    finite = [value for value in correlations if np.isfinite(value)]
    return MetricValue(float(np.mean(finite))) if finite else MetricValue.na("constant_scores")


def _replication_gain(
    case: ValuationCase,
    output: ValuationOutput,
    peers: Iterable[object],
) -> MetricValue:
    duplicate_pair = case.metadata.get("duplicate_pair")
    if not duplicate_pair:
        return MetricValue.na("not_replication_case")
    original, duplicate = duplicate_pair
    for peer in peers:
        if not (isinstance(peer, tuple) and len(peer) == 2):
            continue
        peer_case, peer_output = peer
        if (
            isinstance(peer_case, ValuationCase)
            and isinstance(peer_output, ValuationOutput)
            and original in peer_output.scores
            and duplicate not in peer_output.scores
        ):
            gain = (
                float(output.scores[original])
                + float(output.scores[duplicate])
                - float(peer_output.scores[original])
            )
            return MetricValue(gain)
    return MetricValue.na("missing_clean_peer_output")


def _rank(scores: Mapping[str, float], owner: str) -> float:
    ordering = sorted(scores, key=lambda item: (-float(scores[item]), item))
    return ordering.index(owner) / max(1, len(ordering) - 1)


def _replication_attack_metrics(
    case: ValuationCase,
    output: ValuationOutput,
    peers: Iterable[object],
) -> Mapping[str, MetricValue]:
    owner = case.metadata.get("replicated_owner")
    factor = case.metadata.get("replication_factor")
    baseline_id = case.metadata.get("replication_baseline_case_id")
    names = (
        "replication_reward_share_gain",
        "replication_score_inflation_ratio",
        "characteristic_replication_inflation_ratio",
        "replication_owner_rank_change",
    )
    if owner not in output.scores or factor is None or not baseline_id:
        return {name: MetricValue.na("not_replication_attack_case") for name in names}
    if int(factor) == 1:
        return {
            "replication_reward_share_gain": MetricValue(0.0),
            "replication_score_inflation_ratio": MetricValue(1.0),
            "characteristic_replication_inflation_ratio": MetricValue(1.0),
            "replication_owner_rank_change": MetricValue(0.0),
        }
    baseline_output = None
    for peer in peers:
        if not (isinstance(peer, tuple) and len(peer) == 2):
            continue
        peer_case, peer_output = peer
        if (
            isinstance(peer_case, ValuationCase)
            and peer_case.case_id == baseline_id
            and isinstance(peer_output, ValuationOutput)
        ):
            baseline_output = peer_output
            break
    if baseline_output is None or owner not in baseline_output.scores:
        return {name: MetricValue.na("missing_replication_baseline") for name in names}

    current_positive = {key: max(0.0, float(value)) for key, value in output.scores.items()}
    clean_positive = {key: max(0.0, float(value)) for key, value in baseline_output.scores.items()}
    current_total = sum(current_positive.values())
    clean_total = sum(clean_positive.values())
    if current_total > 0 and clean_total > 0:
        share_gain = MetricValue(
            current_positive[owner] / current_total - clean_positive[owner] / clean_total
        )
    else:
        share_gain = MetricValue.na("nonpositive_total_reward")

    clean_score = float(baseline_output.scores[owner])
    current_score = float(output.scores[owner])
    score_ratio = (
        MetricValue(current_score / clean_score)
        if clean_score > 0 and current_score >= 0
        else MetricValue.na("nonpositive_baseline_or_attacked_score")
    )
    clean_characteristic = baseline_output.diagnostics.get("characteristic_value")
    current_characteristic = output.diagnostics.get("characteristic_value")
    characteristic_ratio = (
        MetricValue(float(current_characteristic) / float(clean_characteristic))
        if clean_characteristic is not None
        and current_characteristic is not None
        and float(clean_characteristic) > 0
        else MetricValue.na("characteristic_value_unavailable")
    )
    rank_change = MetricValue(_rank(baseline_output.scores, owner) - _rank(output.scores, owner))
    return {
        "replication_reward_share_gain": share_gain,
        "replication_score_inflation_ratio": score_ratio,
        "characteristic_replication_inflation_ratio": characteristic_ratio,
        "replication_owner_rank_change": rank_change,
    }


def evaluate_valuation_metrics(
    case: ValuationCase,
    output: ValuationOutput,
    oracle_output: ValuationOutput | None = None,
    peer_outputs: Iterable[object] = (),
) -> Mapping[str, MetricValue]:
    peers = tuple(peer_outputs)
    if oracle_output is None:
        mae = MetricValue.na("missing_oracle_output")
        spearman = MetricValue.na("missing_oracle_output")
    else:
        scores = np.asarray(_ordered_scores(case, output), dtype=float)
        oracle = np.asarray(_ordered_scores(case, oracle_output), dtype=float)
        mae = MetricValue(float(np.mean(np.abs(scores - oracle))))
        correlation = float(spearmanr(scores, oracle).statistic)
        spearman = (
            MetricValue(correlation)
            if np.isfinite(correlation)
            else MetricValue.na("constant_scores")
        )

    dataset = case.metadata.get("owner_dataset")
    if isinstance(dataset, OwnerDataset):
        top_k = max(1, min(int(output.diagnostics.get("top_k", 3)), len(case.owner_ids)))
        selected = tuple(
            sorted(case.owner_ids, key=lambda owner: (-output.scores[owner], owner))[:top_k]
        )
        topk = MetricValue(dataset.utility_for_owners(selected, use_test=True))
    else:
        topk = MetricValue.na("missing_test_dataset")

    bad_owner = case.metadata.get("bad_owner")
    if bad_owner in output.scores:
        ranking = sorted(case.owner_ids, key=lambda owner: (-output.scores[owner], owner))
        normalized_rank = ranking.index(bad_owner) / max(1, len(ranking) - 1)
        bad_rank = MetricValue(float(normalized_rank))
    else:
        bad_rank = MetricValue.na("missing_bad_owner")

    calls = (
        MetricValue(int(output.utility_calls))
        if output.utility_calls is not None
        else MetricValue.na("missing_utility_calls")
    )
    runtime = output.diagnostics.get("runtime_seconds")
    runtime_metric = (
        MetricValue(float(runtime)) if runtime is not None else MetricValue.na("missing_runtime")
    )
    corrupted = frozenset(case.metadata.get("corrupted_owners", ()))
    if corrupted and corrupted != frozenset(case.owner_ids):
        labels = np.asarray([owner in corrupted for owner in case.owner_ids], dtype=int)
        anomaly_scores = np.asarray([-float(output.scores[owner]) for owner in case.owner_ids])
        corruption_auroc = MetricValue(float(roc_auc_score(labels, anomaly_scores)))
        corruption_auprc = MetricValue(float(average_precision_score(labels, anomaly_scores)))
        predicted = set(
            sorted(case.owner_ids, key=lambda owner: (output.scores[owner], owner))[
                : len(corrupted)
            ]
        )
        predictions = np.asarray([owner in predicted for owner in case.owner_ids], dtype=int)
        corruption_f1 = MetricValue(float(f1_score(labels, predictions)))
    else:
        corruption_auroc = MetricValue.na("missing_corruption_labels")
        corruption_auprc = MetricValue.na("missing_corruption_labels")
        corruption_f1 = MetricValue.na("missing_corruption_labels")

    if isinstance(dataset, OwnerDataset):
        ranking = sorted(case.owner_ids, key=lambda owner: (-output.scores[owner], owner))
        addition_values = [
            dataset.utility_for_owners(ranking[:count], use_test=True)
            for count in range(len(ranking) + 1)
        ]
        removal_values = [
            dataset.utility_for_owners(ranking[count:], use_test=True)
            for count in range(len(ranking) + 1)
        ]
        x_axis = np.linspace(0.0, 1.0, len(ranking) + 1)
        addition_auc = MetricValue(float(np.trapezoid(addition_values, x_axis)))
        removal_auc = MetricValue(float(np.trapezoid(removal_values, x_axis)))
    else:
        addition_auc = MetricValue.na("missing_test_dataset")
        removal_auc = MetricValue.na("missing_test_dataset")

    deletion_effects = case.metadata.get("owner_deletion_effects")
    if isinstance(deletion_effects, Mapping) and set(deletion_effects) == set(case.owner_ids):
        correlation = float(
            spearmanr(
                [output.scores[owner] for owner in case.owner_ids],
                [deletion_effects[owner] for owner in case.owner_ids],
            ).statistic
        )
        utility_recovery = (
            MetricValue(correlation)
            if np.isfinite(correlation)
            else MetricValue.na("constant_scores")
        )
    else:
        utility_recovery = MetricValue.na("missing_owner_deletion_effects")

    clean_reference = case.metadata.get("clean_reference_scores")
    if isinstance(clean_reference, Mapping) and set(clean_reference) == set(case.owner_ids):
        clean_correlation = float(
            kendalltau(
                [output.scores[owner] for owner in case.owner_ids],
                [clean_reference[owner] for owner in case.owner_ids],
            ).statistic
        )
        noise_clean_rank_correlation = (
            MetricValue(clean_correlation)
            if np.isfinite(clean_correlation)
            else MetricValue.na("constant_scores")
        )
    else:
        noise_clean_rank_correlation = MetricValue.na("missing_clean_reference_scores")

    stay_probabilities = case.metadata.get("stay_probabilities")
    deletion_alpha = case.metadata.get("deletion_tail_alpha")
    deletion_k = case.metadata.get("deletion_selection_k")
    if (
        isinstance(stay_probabilities, Mapping)
        and set(stay_probabilities) == set(case.owner_ids)
        and deletion_alpha is not None
        and deletion_k is not None
    ):
        alpha = float(deletion_alpha)
        selection_k = int(deletion_k)

        def deletion_distribution(selected: tuple[str, ...]) -> list[tuple[float, float]]:
            outcomes = []
            for survivor_count in range(len(case.owner_ids) + 1):
                for survivors in combinations(case.owner_ids, survivor_count):
                    survivor_set = set(survivors)
                    probability = 1.0
                    for owner in case.owner_ids:
                        stay = float(stay_probabilities[owner])
                        probability *= stay if owner in survivor_set else 1.0 - stay
                    retained = tuple(owner for owner in selected if owner in survivor_set)
                    outcomes.append((float(case.utility(retained)), probability))
            return outcomes

        def lower_tail(outcomes: list[tuple[float, float]]) -> float:
            remaining = alpha
            total = 0.0
            for value, probability in sorted(outcomes):
                mass = min(remaining, probability)
                total += mass * value
                remaining -= mass
                if remaining <= 1e-15:
                    break
            return total / alpha

        selected_set = set(
            sorted(case.owner_ids, key=lambda owner: (-float(output.scores[owner]), owner))[
                :selection_k
            ]
        )
        selected = tuple(owner for owner in case.owner_ids if owner in selected_set)
        candidate_sets = tuple(combinations(case.owner_ids, selection_k))
        expected_by_set = {
            subset: sum(value * probability for value, probability in deletion_distribution(subset))
            for subset in candidate_sets
        }
        tail_by_set = {
            subset: lower_tail(deletion_distribution(subset)) for subset in candidate_sets
        }
        selected_expected = expected_by_set[selected]
        selected_tail = tail_by_set[selected]
        oracle_expected = max(expected_by_set.values())
        oracle_tail = max(tail_by_set.values())
        post_deletion_expected_utility_ratio = (
            MetricValue(selected_expected / oracle_expected)
            if oracle_expected > 0
            else MetricValue.na("nonpositive_deletion_expected_utility_oracle")
        )
        post_deletion_tail_utility_ratio = (
            MetricValue(selected_tail / oracle_tail)
            if oracle_tail > 0
            else MetricValue.na("nonpositive_deletion_tail_utility_oracle")
        )
    else:
        post_deletion_expected_utility_ratio = MetricValue.na("missing_deletion_distribution")
        post_deletion_tail_utility_ratio = MetricValue.na("missing_deletion_distribution")

    efficiency = efficiency_residual(case, output)
    dummy = dummy_violation(case, output)
    symmetry = symmetry_gap(case, output)
    least_core = least_core_max_violation(case, output)
    split_pair = case.metadata.get("split_pair")
    split_change = (
        MetricValue(
            sum(float(output.scores[owner]) for owner in split_pair)
            - float(case.metadata["unsplit_value"])
        )
        if split_pair and "unsplit_value" in case.metadata
        else MetricValue.na("not_owner_split_case")
    )
    replication_metrics = _replication_attack_metrics(case, output, peers)
    return {
        "score_mae": mae,
        "score_spearman": spearman,
        "topk_test_utility": topk,
        "bad_owner_rank": bad_rank,
        "corruption_auroc": corruption_auroc,
        "corruption_auprc": corruption_auprc,
        "corruption_topk_f1": corruption_f1,
        "addition_auc": addition_auc,
        "removal_auc": removal_auc,
        "utility_recovery": utility_recovery,
        "noise_clean_rank_correlation": noise_clean_rank_correlation,
        "post_deletion_expected_utility_ratio": post_deletion_expected_utility_ratio,
        "post_deletion_tail_utility_ratio": post_deletion_tail_utility_ratio,
        "efficiency_residual": MetricValue(efficiency),
        "dummy_violation": MetricValue(dummy)
        if dummy is not None
        else MetricValue.na("missing_dummy_owners"),
        "symmetry_gap": MetricValue(symmetry)
        if symmetry is not None
        else MetricValue.na("missing_symmetric_groups"),
        "least_core_max_violation": MetricValue(least_core)
        if least_core is not None
        else MetricValue.na("not_least_core_output"),
        "replication_gain": _replication_gain(case, output, peers),
        **replication_metrics,
        "split_payoff_change": split_change,
        "kendall_stability": _stability(case, output, peers),
        "utility_calls": calls,
        "runtime_seconds": runtime_metric,
    }


def _ndcg(predicted: np.ndarray, truth: np.ndarray) -> float:
    order = np.argsort(-predicted, kind="stable")
    ideal = np.argsort(-truth, kind="stable")
    gains = np.maximum(truth, 0.0)
    discounts = np.log2(np.arange(2, len(truth) + 2))
    denominator = float(np.sum(gains[ideal] / discounts))
    return float(np.sum(gains[order] / discounts) / denominator) if denominator else 1.0


def _gini(values: list[float]) -> MetricValue:
    array = np.asarray(values, dtype=float)
    if not len(array) or np.allclose(array.sum(), 0.0):
        return MetricValue.na("no_positive_payments")
    difference = np.abs(array[:, None] - array[None, :]).sum()
    return MetricValue(float(difference / (2 * len(array) * array.sum())))


def evaluate_valuation_market_metrics(
    setting: ValuationMechanismSetting,
    output: ValuationOutput,
    oracle_output: ValuationOutput | None,
) -> Mapping[str, MetricValue]:
    """Evaluate estimation and market consequences under one common bridge."""
    predicted_decision = bridge_valuation_scores(setting, output.scores)
    runtime = output.diagnostics.get("time_to_error")
    time_to_error = (
        MetricValue(float(runtime))
        if runtime is not None
        else MetricValue.na("missing_error_trace")
    )
    predicted_payments = [
        float(predicted_decision.payments.get(owner, Decimal("0"))) for owner in setting.owner_ids
    ]
    total_payment = sum(predicted_decision.payments.values(), Decimal("0"))
    buyer_utility = predicted_decision.welfare - float(total_payment)
    ir_violations = sum(
        predicted_decision.payments.get(owner, Decimal("0")) < setting.costs[owner]
        for owner in predicted_decision.selected_ids
        if owner in setting.costs and owner in predicted_decision.payments
    )
    duplicate_spend = (
        MetricValue(
            float(
                sum(
                    (
                        predicted_decision.payments.get(owner, Decimal("0"))
                        for owner in setting.duplicate_owners
                    ),
                    Decimal("0"),
                )
            )
        )
        if setting.duplicate_owners
        else MetricValue.na("missing_duplicate_owners")
    )
    noisy_spend = (
        MetricValue(
            float(
                sum(
                    (
                        predicted_decision.payments.get(owner, Decimal("0"))
                        for owner in setting.noisy_owners
                    ),
                    Decimal("0"),
                )
            )
        )
        if setting.noisy_owners
        else MetricValue.na("missing_noisy_owners")
    )
    base = {
        "time_to_error": time_to_error,
        "payment_gini": _gini(predicted_payments),
        "valuation_buyer_utility": MetricValue(float(buyer_utility)),
        "valuation_budget_violation": MetricValue(total_payment > setting.budget),
        "valuation_ir_violation_count": MetricValue(int(ir_violations)),
        "duplicate_spend": duplicate_spend,
        "noisy_spend": noisy_spend,
    }
    oracle_metric_names = (
        "score_ndcg",
        "normalized_score_mae",
        "max_score_error",
        "payment_mae",
        "payment_rank_correlation",
        "payment_conservation_error",
        "welfare_regret",
        "allocation_regret",
        "decision_flip_rate",
        "sequential_stopping_regret",
    )
    if oracle_output is None:
        return {
            **base,
            **{name: MetricValue.na("missing_oracle_output") for name in oracle_metric_names},
        }

    predicted = np.asarray(
        [float(output.scores[owner]) for owner in setting.owner_ids], dtype=float
    )
    truth = np.asarray(
        [float(oracle_output.scores[owner]) for owner in setting.owner_ids], dtype=float
    )
    oracle_decision = bridge_valuation_scores(setting, oracle_output.scores)
    oracle_payments = [
        float(oracle_decision.payments.get(owner, Decimal("0"))) for owner in setting.owner_ids
    ]
    scale = max(float(np.mean(np.abs(truth))), 1e-12)
    if np.ptp(predicted_payments) == 0 or np.ptp(oracle_payments) == 0:
        payment_rank = MetricValue.na("constant_payments")
    else:
        payment_correlation = float(spearmanr(predicted_payments, oracle_payments).statistic)
        payment_rank = MetricValue(payment_correlation)
    predicted_set = set(predicted_decision.selected_ids)
    oracle_set = set(oracle_decision.selected_ids)
    realized_welfare = sum(
        float(oracle_output.scores[owner]) for owner in predicted_decision.selected_ids
    )
    oracle_welfare = sum(
        float(oracle_output.scores[owner]) for owner in oracle_decision.selected_ids
    )
    sequential_regret = (
        MetricValue(abs((predicted_decision.stop_index or 0) - (oracle_decision.stop_index or 0)))
        if setting.mechanism == "sequential_acquisition"
        else MetricValue.na("not_sequential_acquisition")
    )
    return {
        **base,
        "score_ndcg": MetricValue(_ndcg(predicted, truth)),
        "normalized_score_mae": MetricValue(float(np.mean(np.abs(predicted - truth))) / scale),
        "max_score_error": MetricValue(float(np.max(np.abs(predicted - truth)))),
        "payment_mae": MetricValue(
            float(np.mean(np.abs(np.asarray(predicted_payments) - np.asarray(oracle_payments))))
        ),
        "payment_rank_correlation": payment_rank,
        "payment_conservation_error": MetricValue(
            abs(sum(predicted_payments) - sum(oracle_payments))
        ),
        "welfare_regret": MetricValue(max(0.0, oracle_welfare - realized_welfare)),
        "allocation_regret": MetricValue(
            len(predicted_set.symmetric_difference(oracle_set)) / len(setting.owner_ids)
        ),
        "decision_flip_rate": MetricValue(
            len(predicted_set.symmetric_difference(oracle_set)) / len(setting.owner_ids)
        ),
        "sequential_stopping_regret": sequential_regret,
    }


def new_usable_record_share(delivery: object, selected_ids: Iterable[str]) -> MetricValue:
    """Count each new usable ID once across sellers, retaining all rows in the denominator."""
    if not isinstance(delivery, Mapping):
        return MetricValue.na("missing_delivery_records")
    existing = delivery.get("existing_ids")
    by_seller = delivery.get("by_seller")
    if not isinstance(existing, (list, tuple)) or not isinstance(by_seller, Mapping):
        return MetricValue.na("missing_delivery_records")
    if any(not isinstance(key, str) or not key.strip() for key in existing):
        return MetricValue.na("invalid_delivery_record")

    usable = set()
    delivered = 0
    for seller in selected_ids:
        rows = by_seller.get(seller)
        if not isinstance(rows, (list, tuple)):
            return MetricValue.na("missing_delivery_records")
        delivered += len(rows)
        for row in rows:
            if not isinstance(row, Mapping) or not isinstance(row.get("usable"), bool):
                return MetricValue.na("invalid_delivery_record")
            key = row.get("id")
            if not isinstance(key, str) or not key.strip():
                return MetricValue.na("invalid_delivery_record")
            if row["usable"]:
                usable.add(key)

    if not delivered:
        return MetricValue.na("no_delivery")
    usable.difference_update(existing)
    return MetricValue(len(usable) / delivered)


def evaluate_procurement_metrics(
    case: ProcurementCase,
    output: MarketOutcome,
    spec: MethodSpec,
    oracle_output: MarketOutcome | None = None,
    *,
    method: Any | None = None,
    seed: int = 0,
) -> Mapping[str, MetricValue]:
    validate_market_structure(case.public, output)
    if oracle_output is not None:
        validate_market_structure(case.public, oracle_output)
    realized = float(case.public.utility(output.selected_ids))
    empty_utility = float(case.public.utility(()))
    if oracle_output is None:
        oracle_ratio = MetricValue.na("missing_oracle_output")
        normalized_oracle_gain_ratio = MetricValue.na("missing_oracle_output")
        oracle_metric = MetricValue.na("missing_oracle_output")
    else:
        oracle_utility = float(case.public.utility(oracle_output.selected_ids))
        oracle_ratio = (
            MetricValue(realized / oracle_utility)
            if oracle_utility
            else MetricValue.na("zero_oracle_utility")
        )
        oracle_gain = oracle_utility - empty_utility
        normalized_oracle_gain_ratio = (
            MetricValue((realized - empty_utility) / oracle_gain)
            if abs(oracle_gain) > 1e-15
            else MetricValue.na("zero_oracle_gain_over_empty_set")
        )
        oracle_metric = MetricValue(oracle_utility)
    efficiency_loss = (
        MetricValue(1.0 - float(oracle_ratio.value))
        if oracle_ratio.applicable
        else MetricValue.na(oracle_ratio.reason or "missing_oracle_output")
    )
    singleton_share = case.metadata.get("largest_singleton_share")
    query_count = output.diagnostics.get("utility_query_count")
    value_oracle_queries = (
        MetricValue(int(query_count))
        if query_count is not None
        else MetricValue.na("method_does_not_report_value_oracle_queries")
    )

    total_payment = sum((payment.amount for payment in output.payments), start=Decimal("0"))
    payment_complete = procurement_payment_complete(output, spec.capabilities)
    _, receipts = payment_totals(output)
    budget_violation = total_payment > case.public.budget
    budget_used = float(total_payment / case.public.budget) if case.public.budget else 0.0
    if "truthful_payments" not in spec.capabilities:
        ir = MetricValue.na("truthful_payments_unsupported")
    elif not payment_complete:
        ir = MetricValue.na("missing_payments")
    elif not set(output.selected_ids).issubset(case.true_costs):
        ir = MetricValue.na("missing_true_types")
    else:
        ir = MetricValue(
            sum(receipts[seller] < case.true_costs[seller] for seller in output.selected_ids)
        )

    dataset = case.metadata.get("owner_dataset")
    if isinstance(dataset, OwnerDataset) and dataset.duplicate_of and payment_complete:
        duplicate_spend = sum(
            (
                payment.amount
                for payment in output.payments
                if payment.payee_id in dataset.duplicate_of
            ),
            start=Decimal("0"),
        )
        duplicate_ratio = MetricValue(
            float(duplicate_spend / total_payment) if total_payment else 0.0
        )
    else:
        duplicate_ratio = MetricValue.na("missing_duplicate_bundle")
    if isinstance(dataset, OwnerDataset) and any(dataset.noise_rates.values()) and payment_complete:
        noisy_spend = sum(
            (
                payment.amount
                for payment in output.payments
                if dataset.noise_rates.get(payment.payee_id, 0.0) > 0
            ),
            start=Decimal("0"),
        )
        noisy_ratio = MetricValue(float(noisy_spend / total_payment) if total_payment else 0.0)
    else:
        noisy_ratio = MetricValue.na("missing_noisy_bundle")

    report_audit = audit_procurement_reports(case, output, spec, method, seed)
    deviation = _audit_metric(report_audit.max_deviation_gain)
    profitable_count = _audit_metric(report_audit.profitable_deviation_count)

    if method is not None and "strategic_reports" in spec.capabilities:
        monotonicity_violations = 0
        critical_gaps: list[float] = []
        payment_by_seller = receipts
        for seller in case.public.seller_ids:
            original = case.public.reported_costs[seller]
            lower = original / Decimal("2")
            lower_public = ProcurementInput(
                seller_ids=case.public.seller_ids,
                reported_costs={**case.public.reported_costs, seller: lower},
                budget=case.public.budget,
                utility=case.public.utility,
                seller_values=case.public.seller_values,
                metadata=case.public.metadata,
            )
            if (
                seller in output.selected_ids
                and seller not in method.allocate(lower_public, seed).selected_ids
            ):
                monotonicity_violations += 1
            if seller not in output.selected_ids or seller not in payment_by_seller:
                continue
            low = original
            high = case.public.budget
            if (
                seller
                in method.allocate(
                    ProcurementInput(
                        seller_ids=case.public.seller_ids,
                        reported_costs={**case.public.reported_costs, seller: high},
                        budget=case.public.budget,
                        utility=case.public.utility,
                        seller_values=case.public.seller_values,
                        metadata=case.public.metadata,
                    ),
                    seed,
                ).selected_ids
            ):
                threshold = high
            else:
                for _ in range(32):
                    midpoint = (low + high) / Decimal("2")
                    public = ProcurementInput(
                        seller_ids=case.public.seller_ids,
                        reported_costs={**case.public.reported_costs, seller: midpoint},
                        budget=case.public.budget,
                        utility=case.public.utility,
                        seller_values=case.public.seller_values,
                        metadata=case.public.metadata,
                    )
                    if seller in method.allocate(public, seed).selected_ids:
                        low = midpoint
                    else:
                        high = midpoint
                threshold = low
            critical_gaps.append(abs(float(payment_by_seller[seller] - threshold)))
        allocation_monotonicity = MetricValue(monotonicity_violations)
        critical_payment_gap = (
            MetricValue(max(critical_gaps)) if critical_gaps else MetricValue.na("no_paid_winners")
        )
    else:
        allocation_monotonicity = MetricValue.na("strategic_audit_unavailable")
        critical_payment_gap = MetricValue.na("strategic_audit_unavailable")

    if payment_complete:
        buyer_utility = MetricValue(realized - float(total_payment))
        selected_cost = sum(
            (
                case.true_costs[seller]
                for seller in output.selected_ids
                if seller in case.true_costs
            ),
            Decimal("0"),
        )
        seller_surplus = (
            MetricValue(float(total_payment - selected_cost))
            if set(output.selected_ids).issubset(case.true_costs)
            else MetricValue.na("missing_true_types")
        )
    else:
        buyer_utility = MetricValue.na("missing_payments")
        seller_surplus = MetricValue.na("missing_payments")

    query_estimate = output.diagnostics.get("private_query_estimate")
    query_truth = output.diagnostics.get("private_query_truth")
    if query_estimate is not None and query_truth is not None:
        query_error = abs(float(query_estimate) - float(query_truth))
        private_query_absolute_error = MetricValue(query_error)
        accuracy_target = case.public.metadata.get("target_accuracy")
        accuracy_target_shortfall = (
            MetricValue(
                max(0.0, query_error / max(1, len(case.public.seller_ids)) - float(accuracy_target))
            )
            if accuracy_target is not None
            else MetricValue.na("missing_accuracy_target")
        )
    else:
        private_query_absolute_error = MetricValue.na("missing_private_query_transcript")
        accuracy_target_shortfall = MetricValue.na("missing_private_query_transcript")
    purchased = output.diagnostics.get("purchased_privacy")
    purchased_privacy = (
        MetricValue(float(purchased))
        if purchased is not None
        else MetricValue.na("missing_privacy_contract")
    )
    privacy_payment_efficiency = (
        MetricValue(float(purchased) / float(total_payment))
        if payment_complete and purchased is not None and total_payment > 0
        else MetricValue.na("missing_payment_or_privacy_contract")
    )
    contract_violation = output.diagnostics.get("contract_violation")
    privacy_contract_violation = (
        MetricValue(bool(contract_violation))
        if contract_violation is not None
        else MetricValue.na("missing_privacy_contract_check")
    )
    achieved_variance = output.diagnostics.get("achieved_variance")
    variance_target = case.public.metadata.get("variance_target")
    variance_target_shortfall = (
        MetricValue(max(0.0, float(achieved_variance) - float(variance_target)))
        if achieved_variance is not None and variance_target is not None
        else MetricValue.na("missing_variance_contract")
    )
    privacy_epsilon = output.diagnostics.get("privacy_epsilon")
    if (
        privacy_epsilon is not None
        and payment_complete
        and set(output.selected_ids).issubset(case.true_costs)
    ):
        epsilon = float(privacy_epsilon)
        privacy_cost_semantics = output.diagnostics.get(
            "privacy_cost_semantics", "linear_per_epsilon"
        )

        def realized_privacy_cost(seller: str, release_epsilon: float) -> float:
            base = float(case.true_costs[seller])
            return (
                base * release_epsilon if privacy_cost_semantics == "linear_per_epsilon" else base
            )

        payment_by_seller = {seller: float(amount) for seller, amount in receipts.items()}
        privacy_ir_violation_count = MetricValue(
            sum(
                payment_by_seller.get(seller, 0.0) + 1e-12 < realized_privacy_cost(seller, epsilon)
                for seller in output.selected_ids
            )
        )
        if method is not None:
            baseline_utilities = {
                seller: (
                    payment_by_seller.get(seller, 0.0) - realized_privacy_cost(seller, epsilon)
                    if seller in output.selected_ids
                    else 0.0
                )
                for seller in case.public.seller_ids
            }
            gains: list[float] = []
            profitable = 0
            monotonicity = 0
            for seller in case.public.seller_ids:
                original = case.public.reported_costs[seller]
                lower_public = ProcurementInput(
                    seller_ids=case.public.seller_ids,
                    reported_costs={
                        **case.public.reported_costs,
                        seller: original / Decimal("2"),
                    },
                    budget=case.public.budget,
                    utility=case.public.utility,
                    seller_values=case.public.seller_values,
                    metadata=case.public.metadata,
                )
                if (
                    seller in output.selected_ids
                    and seller not in method.allocate(lower_public, seed).selected_ids
                ):
                    monotonicity += 1
                for multiplier in (
                    Decimal("0.5"),
                    Decimal("0.75"),
                    Decimal("1.25"),
                    Decimal("1.5"),
                    Decimal("2"),
                ):
                    attacked = ProcurementInput(
                        seller_ids=case.public.seller_ids,
                        reported_costs={
                            **case.public.reported_costs,
                            seller: original * multiplier,
                        },
                        budget=case.public.budget,
                        utility=case.public.utility,
                        seller_values=case.public.seller_values,
                        metadata=case.public.metadata,
                    )
                    attacked_output = method.allocate(attacked, seed)
                    attacked_payment = next(
                        (
                            float(payment.amount)
                            for payment in attacked_output.payments
                            if payment.payee_id == seller
                        ),
                        0.0,
                    )
                    attacked_epsilon = float(
                        attacked_output.diagnostics.get("privacy_epsilon", 0.0)
                    )
                    attacked_utility = (
                        attacked_payment - realized_privacy_cost(seller, attacked_epsilon)
                        if seller in attacked_output.selected_ids
                        else 0.0
                    )
                    gain = attacked_utility - baseline_utilities[seller]
                    gains.append(gain)
                    profitable += gain > 1e-9
            privacy_max_deviation_gain = MetricValue(max(gains, default=0.0))
            privacy_profitable_deviation_count = MetricValue(profitable)
            privacy_allocation_monotonicity_violation = MetricValue(monotonicity)
        else:
            privacy_max_deviation_gain = MetricValue.na("privacy_strategic_audit_disabled")
            privacy_profitable_deviation_count = MetricValue.na("privacy_strategic_audit_disabled")
            privacy_allocation_monotonicity_violation = MetricValue.na(
                "privacy_strategic_audit_disabled"
            )
    else:
        privacy_ir_violation_count = MetricValue.na("missing_per_seller_privacy_epsilon")
        privacy_max_deviation_gain = MetricValue.na("missing_per_seller_privacy_epsilon")
        privacy_profitable_deviation_count = MetricValue.na("missing_per_seller_privacy_epsilon")
        privacy_allocation_monotonicity_violation = MetricValue.na(
            "missing_per_seller_privacy_epsilon"
        )
    selected_menu_costs = output.diagnostics.get("selected_menu_costs")
    if isinstance(selected_menu_costs, Mapping) and payment_complete:
        menu_payments = {seller: float(amount) for seller, amount in receipts.items()}
        variance_menu_ir_violation_count = MetricValue(
            sum(
                menu_payments.get(seller, 0.0) + 1e-12 < float(cost)
                for seller, cost in selected_menu_costs.items()
            )
        )
    else:
        variance_menu_ir_violation_count = MetricValue.na("missing_selected_variance_menu")

    metrics = {
        "realized_utility": MetricValue(realized),
        "oracle_ratio": oracle_ratio,
        "normalized_oracle_gain_ratio": normalized_oracle_gain_ratio,
        "oracle_utility": oracle_metric,
        "procurement_efficiency_loss": efficiency_loss,
        "largest_singleton_share": (
            MetricValue(float(singleton_share))
            if singleton_share is not None
            else MetricValue.na("setting_does_not_declare_singleton_share")
        ),
        "value_oracle_queries": value_oracle_queries,
        "total_payment": MetricValue(str(total_payment))
        if payment_complete
        else MetricValue.na("missing_payments"),
        "budget_used_ratio": MetricValue(budget_used)
        if payment_complete
        else MetricValue.na("missing_payments"),
        "budget_violation": MetricValue(bool(budget_violation))
        if payment_complete
        else MetricValue.na("missing_payments"),
        "seller_ir_violation_count": ir,
        "duplicate_spend_ratio": duplicate_ratio,
        "noisy_spend_ratio": noisy_ratio,
        "max_deviation_gain": deviation,
        "profitable_deviation_count": profitable_count,
        "empirical_report_leakage_bits_mean": _audit_metric(report_audit.mean_leakage_bits),
        "empirical_report_leakage_ratio_max": _audit_metric(report_audit.max_leakage_ratio),
        "adversarial_constraint_failure_rate": _audit_metric(report_audit.constraint_failure_rate),
        "adversarial_budget_failure_rate": _audit_metric(report_audit.budget_failure_rate),
        "adversarial_ir_failure_rate": _audit_metric(report_audit.ir_failure_rate),
        "adversarial_worst_deficit_ratio": _audit_metric(report_audit.worst_deficit_ratio),
        "allocation_monotonicity_violation": allocation_monotonicity,
        "critical_payment_gap": critical_payment_gap,
        "buyer_utility": buyer_utility,
        "seller_surplus": seller_surplus,
        "private_query_absolute_error": private_query_absolute_error,
        "accuracy_target_shortfall": accuracy_target_shortfall,
        "purchased_privacy": purchased_privacy,
        "privacy_payment_efficiency": privacy_payment_efficiency,
        "privacy_contract_violation": privacy_contract_violation,
        "variance_target_shortfall": variance_target_shortfall,
        "privacy_ir_violation_count": privacy_ir_violation_count,
        "privacy_max_deviation_gain": privacy_max_deviation_gain,
        "privacy_profitable_deviation_count": privacy_profitable_deviation_count,
        "privacy_allocation_monotonicity_violation": privacy_allocation_monotonicity_violation,
        "variance_menu_ir_violation_count": variance_menu_ir_violation_count,
    }
    if "delivery_records" in case.metadata:
        metrics["new_usable_record_share"] = new_usable_record_share(
            case.metadata["delivery_records"], output.selected_ids
        )
    return metrics


def _allocation_pairs(output: MarketOutcome) -> tuple[tuple[str, str], ...]:
    return tuple(
        (allocation.actor_id, allocation.counterparty_id)
        for allocation in output.allocations
        if allocation.counterparty_id is not None
    )


def evaluate_trading_metrics(
    case: TradeCase,
    output: MarketOutcome,
    spec: MethodSpec,
    oracle_output: MarketOutcome | None = None,
    *,
    method: Any | None = None,
    seed: int = 0,
) -> Mapping[str, MetricValue]:
    validate_market_structure(case.public, output)
    if oracle_output is not None:
        validate_market_structure(case.public, oracle_output)
    payment_complete = trading_payment_complete(output, spec.capabilities)
    pairs = _allocation_pairs(output)
    truth_complete = all(
        buyer in case.true_values and seller in case.true_costs for buyer, seller in pairs
    )
    realized = (
        sum(
            (case.true_values[buyer] - case.true_costs[seller] for buyer, seller in pairs),
            start=Decimal("0"),
        )
        if truth_complete
        else None
    )
    oracle_gft: Decimal | None = None
    if not truth_complete:
        ratio = MetricValue.na("missing_true_types")
        oracle_gft_metric = MetricValue.na("missing_true_types")
    elif oracle_output is None:
        ratio = MetricValue.na("missing_oracle_output")
        oracle_gft_metric = MetricValue.na("missing_oracle_output")
    else:
        oracle_gft = sum(
            (
                case.true_values[buyer] - case.true_costs[seller]
                for buyer, seller in _allocation_pairs(oracle_output)
            ),
            start=Decimal("0"),
        )
        ratio = (
            MetricValue(float(realized / oracle_gft))
            if oracle_gft
            else MetricValue.na("zero_oracle_gain")
        )
        oracle_gft_metric = MetricValue(float(oracle_gft))

    allocated_buyers = {buyer for buyer, _ in pairs}
    allocated_sellers = {seller for _, seller in pairs}
    buyer_payments = {
        buyer: sum(
            (payment.amount for payment in output.payments if payment.payer_id == buyer),
            start=Decimal("0"),
        )
        for buyer in case.public.buyer_ids
    }
    seller_receipts = {
        seller: sum(
            (payment.amount for payment in output.payments if payment.payee_id == seller),
            start=Decimal("0"),
        )
        for seller in case.public.seller_ids
    }
    buyer_surplus = (
        sum(
            (
                (case.true_values[buyer] if buyer in allocated_buyers else Decimal("0"))
                - buyer_payments[buyer]
                for buyer in case.public.buyer_ids
            ),
            start=Decimal("0"),
        )
        if truth_complete
        else None
    )
    seller_revenue = sum(seller_receipts.values(), start=Decimal("0"))
    platform_in = sum(
        (payment.amount for payment in output.payments if payment.payee_id == "platform"),
        start=Decimal("0"),
    )
    platform_out = sum(
        (payment.amount for payment in output.payments if payment.payer_id == "platform"),
        start=Decimal("0"),
    )
    auctioneer_surplus = platform_in - platform_out
    total_buyer_payment = sum(
        (
            payment.amount
            for payment in output.payments
            if payment.payer_id in case.public.buyer_ids
        ),
        Decimal("0"),
    )
    total_seller_receipt = sum(
        (
            payment.amount
            for payment in output.payments
            if payment.payee_id in case.public.seller_ids
        ),
        Decimal("0"),
    )
    strong_budget_balance = (
        MetricValue(total_buyer_payment == total_seller_receipt)
        if payment_complete
        else MetricValue.na("missing_payments")
    )
    if not payment_complete:
        individual_rationality = MetricValue.na("missing_payments")
        weak_budget_balance = MetricValue.na("missing_payments")
    elif not truth_complete:
        individual_rationality = MetricValue.na("missing_true_types")
        weak_budget_balance = MetricValue(bool(auctioneer_surplus >= 0))
    else:
        buyer_ir = all(
            (case.true_values[buyer] if buyer in allocated_buyers else Decimal(0))
            - buyer_payments[buyer]
            >= 0
            for buyer in case.public.buyer_ids
        )
        seller_ir = all(
            seller_receipts[seller]
            - (case.true_costs[seller] if seller in allocated_sellers else Decimal(0))
            >= 0
            for seller in case.public.seller_ids
        )
        individual_rationality = MetricValue(buyer_ir and seller_ir)
        weak_budget_balance = MetricValue(bool(auctioneer_surplus >= 0))

    report_audit = audit_trading_reports(case, output, spec, method, seed)
    deviation = _audit_metric(report_audit.max_deviation_gain)
    profitable_count = _audit_metric(report_audit.profitable_deviation_count)

    quantity_metric = (
        MetricValue(
            float(sum((allocation.quantity for allocation in output.allocations), Decimal("0")))
        )
        if "multi_unit" in spec.capabilities
        else MetricValue.na("single_unit_only")
    )
    oracle_pairs = _allocation_pairs(oracle_output) if oracle_output is not None else ()
    trade_count_loss = (
        MetricValue(max(0, len(oracle_pairs) - len(pairs)))
        if oracle_output is not None
        else MetricValue.na("missing_oracle_output")
    )
    efficient_trade_count = (
        MetricValue(len(oracle_pairs))
        if oracle_output is not None
        else MetricValue.na("missing_oracle_output")
    )
    normalized_trade_loss = (
        MetricValue(max(0, len(oracle_pairs) - len(pairs)) / len(oracle_pairs))
        if oracle_output is not None and oracle_pairs
        else MetricValue.na(
            "zero_efficient_trades" if oracle_output is not None else "missing_oracle_output"
        )
    )
    false_trade_count = (
        MetricValue(
            sum(
                case.true_values[buyer] < case.true_costs[seller]
                for buyer, seller in pairs
                if buyer in case.true_values and seller in case.true_costs
            )
        )
        if truth_complete
        else MetricValue.na("missing_true_types")
    )
    seller_surplus_value = (
        sum(
            (
                seller_receipts[seller]
                - (case.true_costs[seller] if seller in allocated_sellers else Decimal("0"))
                for seller in case.public.seller_ids
            ),
            Decimal("0"),
        )
        if truth_complete and payment_complete
        else None
    )
    matched_prices = [float(buyer_payments[buyer]) for buyer, _ in pairs]
    price_dispersion = (
        MetricValue(float(np.std(matched_prices)))
        if payment_complete and matched_prices
        else MetricValue.na("missing_trade_prices")
    )
    participant_surplus_ratio = (
        MetricValue(float((buyer_surplus + seller_surplus_value) / oracle_gft))
        if buyer_surplus is not None
        and seller_surplus_value is not None
        and oracle_gft is not None
        and oracle_gft > 0
        else MetricValue.na("participant_surplus_or_oracle_unavailable")
    )

    return {
        "realized_gain_from_trade": MetricValue(float(realized))
        if realized is not None
        else MetricValue.na("missing_true_types"),
        "gain_from_trade_ratio": ratio,
        "oracle_gain_from_trade": oracle_gft_metric,
        "allocation_efficiency": ratio,
        "trade_count": MetricValue(len(pairs)),
        "trade_count_loss": trade_count_loss,
        "normalized_trade_loss": normalized_trade_loss,
        "efficient_trade_count": efficient_trade_count,
        "participant_surplus_ratio": participant_surplus_ratio,
        "false_trade_count": false_trade_count,
        "seller_revenue": MetricValue(str(seller_revenue))
        if payment_complete
        else MetricValue.na("missing_payments"),
        "buyer_surplus": MetricValue(str(buyer_surplus))
        if payment_complete and buyer_surplus is not None
        else MetricValue.na("missing_payments" if not payment_complete else "missing_true_types"),
        "auctioneer_surplus": MetricValue(str(auctioneer_surplus))
        if payment_complete
        else MetricValue.na("missing_payments"),
        "individual_rationality": individual_rationality,
        "weak_budget_balance": weak_budget_balance,
        "strong_budget_balance": strong_budget_balance,
        "seller_surplus_trading": (
            MetricValue(str(seller_surplus_value))
            if seller_surplus_value is not None
            else MetricValue.na(
                "missing_payments" if not payment_complete else "missing_true_types"
            )
        ),
        "price_dispersion": price_dispersion,
        "quantity_weighted_trade_volume": quantity_metric,
        "max_deviation_gain": deviation,
        "trading_max_deviation_gain": deviation,
        "profitable_deviation_count": profitable_count,
        "empirical_report_leakage_bits_mean": _audit_metric(report_audit.mean_leakage_bits),
        "empirical_report_leakage_ratio_max": _audit_metric(report_audit.max_leakage_ratio),
        "adversarial_constraint_failure_rate": _audit_metric(report_audit.constraint_failure_rate),
        "adversarial_budget_failure_rate": _audit_metric(report_audit.budget_failure_rate),
        "adversarial_ir_failure_rate": _audit_metric(report_audit.ir_failure_rate),
        "adversarial_false_trade_rate": _audit_metric(report_audit.false_trade_failure_rate),
        "adversarial_worst_deficit_ratio": _audit_metric(report_audit.worst_deficit_ratio),
    }


__all__ = [
    "MetricValue",
    "evaluate_procurement_metrics",
    "evaluate_trading_metrics",
    "evaluate_valuation_metrics",
]
