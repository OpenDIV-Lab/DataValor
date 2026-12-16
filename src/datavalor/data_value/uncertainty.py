"""Unified uncertainty and robustness analysis for data valuation reports."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from enum import Enum
from statistics import mean
from typing import Any, Mapping, Sequence

from datavalor.core import ComponentSpec

from .models import ContributionReport, ValuationReport, ValueEstimate

SupportedReport = ContributionReport | ValuationReport


class ReliabilityLevel(str, Enum):
    """Coarse interpretation of the evidence-backed reliability score."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INSUFFICIENT = "insufficient"


@dataclass(frozen=True)
class UncertaintyThresholds:
    """Operational thresholds used to surface material failure conditions."""

    minimum_bootstrap_samples: int = 20
    maximum_relative_interval_width: float = 1.0
    minimum_sign_stability: float = 0.8
    minimum_rank_correlation: float = 0.7
    minimum_top_k_overlap: float = 0.7
    maximum_relative_sensitivity: float = 0.5
    minimum_transfer_rank_correlation: float = 0.5

    def __post_init__(self) -> None:
        if self.minimum_bootstrap_samples < 2:
            raise ValueError("minimum_bootstrap_samples must be at least 2")
        for name in (
            "maximum_relative_interval_width",
            "maximum_relative_sensitivity",
        ):
            value = float(getattr(self, name))
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be finite and non-negative")
        for name in (
            "minimum_sign_stability",
            "minimum_top_k_overlap",
        ):
            value = float(getattr(self, name))
            if not 0 <= value <= 1:
                raise ValueError(f"{name} must be between 0 and 1")
        for name in ("minimum_rank_correlation", "minimum_transfer_rank_correlation"):
            value = float(getattr(self, name))
            if not -1 <= value <= 1:
                raise ValueError(f"{name} must be between -1 and 1")


@dataclass(frozen=True)
class ValuationUncertaintyEvidence:
    """Point report plus repeated or alternative valuation reports."""

    point_report: SupportedReport
    bootstrap_reports: tuple[SupportedReport, ...] = ()
    perturbation_reports: Mapping[str, SupportedReport] = field(default_factory=dict)
    hyperparameter_reports: Mapping[str, SupportedReport] = field(default_factory=dict)
    transfer_reports: Mapping[str, SupportedReport] = field(default_factory=dict)
    confidence_level: float = 0.95
    top_k: int = 3
    thresholds: UncertaintyThresholds = field(default_factory=UncertaintyThresholds)

    def __post_init__(self) -> None:
        if not 0 < self.confidence_level < 1:
            raise ValueError("confidence_level must be between 0 and 1")
        if self.top_k < 1:
            raise ValueError("top_k must be positive")


@dataclass(frozen=True)
class TargetUncertainty:
    """Point estimate and empirical bootstrap uncertainty for one target."""

    target_id: str
    point_estimate: float
    bootstrap_mean: float | None
    lower: float | None
    upper: float | None
    standard_error: float | None
    sign_stability: float | None
    relative_interval_width: float | None
    bootstrap_samples: int


@dataclass(frozen=True)
class RankingStability:
    bootstrap_spearman_mean: float | None
    bootstrap_spearman_min: float | None
    bootstrap_top_k_overlap_mean: float | None
    bootstrap_samples: int


@dataclass(frozen=True)
class SensitivitySummary:
    dimension: str
    cases: int
    mean_relative_shift: float | None
    max_relative_shift: float | None
    worst_case: str | None
    mean_spearman: float | None


@dataclass(frozen=True)
class TransferStability:
    tasks: int
    mean_spearman: float | None
    minimum_spearman: float | None
    mean_sign_agreement: float | None
    worst_task: str | None


@dataclass(frozen=True)
class FailureCondition:
    """Machine-readable reason that an estimate may not be dependable."""

    code: str
    dimension: str
    severity: str
    message: str
    target_id: str | None = None
    observed: float | None = None
    threshold: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "dimension": self.dimension,
            "severity": self.severity,
            "message": self.message,
            "target_id": self.target_id,
            "observed": self.observed,
            "threshold": self.threshold,
        }


@dataclass(frozen=True)
class ValuationUncertaintyReport:
    """Consolidated uncertainty, robustness, transfer, and reliability result."""

    product_id: str
    point_method: str
    confidence_level: float
    estimates: tuple[TargetUncertainty, ...]
    ranking: RankingStability
    perturbation: SensitivitySummary
    hyperparameter: SensitivitySummary
    transfer: TransferStability
    reliability_score: float
    reliability_level: ReliabilityLevel
    failure_conditions: tuple[FailureCondition, ...]
    diagnostics: Mapping[str, Any] = field(default_factory=dict)


class ValuationUncertaintyAnalyzer:
    """Analyze repeated valuation reports without changing their point estimates."""

    @property
    def spec(self) -> ComponentSpec:
        return ComponentSpec(
            "valuation.uncertainty",
            "1.0.0",
            "data_value",
            "uncertainty_analyzer",
            capabilities=(
                "confidence_interval",
                "bootstrap_stability",
                "ranking_stability",
                "perturbation_sensitivity",
                "hyperparameter_sensitivity",
                "transfer_stability",
            ),
        )

    def analyze(self, evidence: ValuationUncertaintyEvidence) -> ValuationUncertaintyReport:
        point_estimates = _estimate_map(evidence.point_report)
        targets = tuple(point_estimates)
        point_values = {target: point_estimates[target].value for target in targets}
        all_reports = (
            tuple(evidence.bootstrap_reports)
            + tuple(evidence.perturbation_reports.values())
            + tuple(evidence.hyperparameter_reports.values())
            + tuple(evidence.transfer_reports.values())
        )
        for report in all_reports:
            _validate_comparable_report(evidence.point_report, report, point_estimates)

        bootstrap_maps = tuple(
            {target: estimate.value for target, estimate in _estimate_map(report).items()}
            for report in evidence.bootstrap_reports
        )
        target_uncertainty = tuple(
            _target_uncertainty(
                target,
                point_values[target],
                tuple(values[target] for values in bootstrap_maps),
                evidence.confidence_level,
            )
            for target in targets
        )
        ranking = _ranking_stability(point_values, bootstrap_maps, evidence.top_k)
        perturbation = _sensitivity_summary(
            "perturbation", point_values, evidence.perturbation_reports
        )
        hyperparameter = _sensitivity_summary(
            "hyperparameter", point_values, evidence.hyperparameter_reports
        )
        transfer = _transfer_stability(point_values, evidence.transfer_reports)
        failures = _failure_conditions(
            target_uncertainty,
            ranking,
            perturbation,
            hyperparameter,
            transfer,
            evidence.thresholds,
        )
        reliability_score = _reliability_score(
            target_uncertainty, ranking, perturbation, hyperparameter, transfer
        )
        insufficient = any(
            condition.code.endswith("_not_assessed")
            or condition.code == "bootstrap_samples_insufficient"
            for condition in failures
        )
        reliability_level = _reliability_level(reliability_score, insufficient)
        return ValuationUncertaintyReport(
            evidence.point_report.product_id,
            evidence.point_report.method,
            evidence.confidence_level,
            target_uncertainty,
            ranking,
            perturbation,
            hyperparameter,
            transfer,
            reliability_score,
            reliability_level,
            tuple(failures),
            diagnostics={
                "targets": len(targets),
                "bootstrap_samples": len(bootstrap_maps),
                "top_k": min(evidence.top_k, len(targets)),
                "thresholds": {
                    name: getattr(evidence.thresholds, name)
                    for name in evidence.thresholds.__dataclass_fields__
                },
            },
        )


def attach_valuation_uncertainty(
    report: SupportedReport,
    uncertainty: ValuationUncertaintyReport,
) -> SupportedReport:
    """Return the original report type with intervals and failure evidence attached."""
    if report.product_id != uncertainty.product_id or report.method != uncertainty.point_method:
        raise ValueError("uncertainty report does not match the valuation report")
    estimates = _report_estimates(report)
    uncertainty_by_id = {item.target_id: item for item in uncertainty.estimates}
    if set(uncertainty_by_id) != {item.target_id for item in estimates}:
        raise ValueError("uncertainty report and valuation report must use the same target IDs")
    updated = []
    for estimate in estimates:
        item = uncertainty_by_id[estimate.target_id]
        values = dict(estimate.uncertainty)
        values["confidence_level"] = uncertainty.confidence_level
        values["reliability_score"] = uncertainty.reliability_score
        for key, value in (
            ("lower", item.lower),
            ("upper", item.upper),
            ("standard_error", item.standard_error),
            ("bootstrap_sign_stability", item.sign_stability),
            ("relative_interval_width", item.relative_interval_width),
        ):
            if value is not None:
                values[key] = value
        target_failures = tuple(
            condition.to_dict()
            for condition in uncertainty.failure_conditions
            if condition.target_id in {None, estimate.target_id}
        )
        updated.append(
            replace(
                estimate,
                uncertainty=values,
                diagnostics={
                    **estimate.diagnostics,
                    "uncertainty_reliability": uncertainty.reliability_level.value,
                    "uncertainty_failure_conditions": target_failures,
                },
            )
        )
    summary = {
        "point_method": uncertainty.point_method,
        "confidence_level": uncertainty.confidence_level,
        "reliability_score": uncertainty.reliability_score,
        "reliability_level": uncertainty.reliability_level.value,
        "failure_conditions": tuple(
            condition.to_dict() for condition in uncertainty.failure_conditions
        ),
        "ranking": {
            "bootstrap_spearman_mean": uncertainty.ranking.bootstrap_spearman_mean,
            "bootstrap_top_k_overlap_mean": (
                uncertainty.ranking.bootstrap_top_k_overlap_mean
            ),
        },
        "perturbation": _summary_dict(uncertainty.perturbation),
        "hyperparameter": _summary_dict(uncertainty.hyperparameter),
        "transfer": {
            "tasks": uncertainty.transfer.tasks,
            "mean_spearman": uncertainty.transfer.mean_spearman,
            "mean_sign_agreement": uncertainty.transfer.mean_sign_agreement,
            "worst_task": uncertainty.transfer.worst_task,
        },
    }
    diagnostics = {**report.diagnostics, "uncertainty": summary}
    if isinstance(report, ContributionReport):
        return replace(report, contributions=tuple(updated), diagnostics=diagnostics)
    return replace(report, estimates=tuple(updated), diagnostics=diagnostics)


def analyze_valuation_uncertainty(
    evidence: ValuationUncertaintyEvidence,
) -> ValuationUncertaintyReport:
    """Functional entry point for the default uncertainty analyzer."""
    return ValuationUncertaintyAnalyzer().analyze(evidence)


def _report_estimates(report: SupportedReport) -> tuple[ValueEstimate, ...]:
    if isinstance(report, ContributionReport):
        return report.contributions
    if isinstance(report, ValuationReport):
        return report.estimates
    raise TypeError("unsupported valuation report type")


def _estimate_map(report: SupportedReport) -> dict[str, ValueEstimate]:
    estimates = _report_estimates(report)
    if not estimates:
        raise ValueError("valuation report must contain estimates")
    result = {}
    for estimate in estimates:
        if estimate.target_id in result:
            raise ValueError("valuation target IDs must be unique")
        if not math.isfinite(float(estimate.value)):
            raise ValueError("valuation values must be finite")
        result[estimate.target_id] = estimate
    return result


def _validate_comparable_report(
    point_report: SupportedReport,
    candidate: SupportedReport,
    point_estimates: Mapping[str, ValueEstimate],
) -> None:
    if candidate.product_id != point_report.product_id:
        raise ValueError("uncertainty reports must use the same product")
    candidate_estimates = _estimate_map(candidate)
    if set(candidate_estimates) != set(point_estimates):
        raise ValueError("uncertainty reports must use the same target IDs")
    for target_id, point in point_estimates.items():
        candidate_estimate = candidate_estimates[target_id]
        if (candidate_estimate.unit, candidate_estimate.currency) != (point.unit, point.currency):
            raise ValueError("uncertainty reports must use the same units and currency")


def _quantile(values: Sequence[float], probability: float) -> float:
    ordered = sorted(float(value) for value in values)
    if len(ordered) == 1:
        return ordered[0]
    position = probability * (len(ordered) - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def _target_uncertainty(
    target_id: str,
    point: float,
    samples: tuple[float, ...],
    confidence_level: float,
) -> TargetUncertainty:
    if not samples:
        return TargetUncertainty(target_id, point, None, None, None, None, None, None, 0)
    alpha = (1 - confidence_level) / 2
    lower = _quantile(samples, alpha)
    upper = _quantile(samples, 1 - alpha)
    sample_mean = sum(samples) / len(samples)
    variance = (
        sum((value - sample_mean) ** 2 for value in samples) / (len(samples) - 1)
        if len(samples) > 1
        else 0.0
    )
    # The bootstrap standard error estimates the sampling variability of the
    # valuation estimator itself, so it is the standard deviation of the
    # bootstrap replicates (not the error of their mean).
    standard_error = math.sqrt(variance)
    tolerance = 1e-12
    if point > tolerance:
        sign_stability = sum(value > 0 for value in samples) / len(samples)
    elif point < -tolerance:
        sign_stability = sum(value < 0 for value in samples) / len(samples)
    else:
        sign_stability = sum(abs(value) <= tolerance for value in samples) / len(samples)
    relative_width = (upper - lower) / max(abs(point), tolerance)
    return TargetUncertainty(
        target_id,
        point,
        sample_mean,
        lower,
        upper,
        standard_error,
        sign_stability,
        relative_width,
        len(samples),
    )


def _average_ranks(values: Mapping[str, float]) -> dict[str, float]:
    ordered = sorted(values, key=lambda target: (values[target], target))
    ranks = {}
    index = 0
    while index < len(ordered):
        end = index + 1
        while end < len(ordered) and values[ordered[end]] == values[ordered[index]]:
            end += 1
        rank = (index + 1 + end) / 2
        for offset in range(index, end):
            ranks[ordered[offset]] = rank
        index = end
    return ranks


def _spearman(left: Mapping[str, float], right: Mapping[str, float]) -> float:
    left_ranks = _average_ranks(left)
    right_ranks = _average_ranks(right)
    targets = tuple(left_ranks)
    left_mean = mean(left_ranks.values())
    right_mean = mean(right_ranks.values())
    numerator = sum(
        (left_ranks[target] - left_mean) * (right_ranks[target] - right_mean)
        for target in targets
    )
    left_scale = math.sqrt(
        sum((left_ranks[target] - left_mean) ** 2 for target in targets)
    )
    right_scale = math.sqrt(
        sum((right_ranks[target] - right_mean) ** 2 for target in targets)
    )
    if left_scale == 0 or right_scale == 0:
        return 1.0 if all(left[target] == right[target] for target in targets) else 0.0
    return numerator / (left_scale * right_scale)


def _top_k(values: Mapping[str, float], k: int) -> set[str]:
    return set(sorted(values, key=lambda target: (-values[target], target))[:k])


def _ranking_stability(
    point: Mapping[str, float],
    samples: Sequence[Mapping[str, float]],
    top_k: int,
) -> RankingStability:
    if not samples:
        return RankingStability(None, None, None, 0)
    k = min(top_k, len(point))
    reference_top = _top_k(point, k)
    correlations = [_spearman(point, sample) for sample in samples]
    overlaps = [len(reference_top & _top_k(sample, k)) / k for sample in samples]
    return RankingStability(
        mean(correlations),
        min(correlations),
        mean(overlaps),
        len(samples),
    )


def _report_value_map(report: SupportedReport) -> dict[str, float]:
    return {target: estimate.value for target, estimate in _estimate_map(report).items()}


def _sensitivity_summary(
    dimension: str,
    point: Mapping[str, float],
    reports: Mapping[str, SupportedReport],
) -> SensitivitySummary:
    if not reports:
        return SensitivitySummary(dimension, 0, None, None, None, None)
    shifts = []
    correlations = []
    worst_case = None
    worst_shift = -1.0
    for case, report in reports.items():
        values = _report_value_map(report)
        case_shifts = [
            abs(values[target] - point[target]) / max(abs(point[target]), 1e-12)
            for target in point
        ]
        case_max = max(case_shifts)
        if case_max > worst_shift:
            worst_shift = case_max
            worst_case = str(case)
        shifts.extend(case_shifts)
        correlations.append(_spearman(point, values))
    return SensitivitySummary(
        dimension,
        len(reports),
        mean(shifts),
        worst_shift,
        worst_case,
        mean(correlations),
    )


def _transfer_stability(
    point: Mapping[str, float],
    reports: Mapping[str, SupportedReport],
) -> TransferStability:
    if not reports:
        return TransferStability(0, None, None, None, None)
    correlations = {}
    sign_agreements = []
    for task, report in reports.items():
        values = _report_value_map(report)
        correlations[str(task)] = _spearman(point, values)
        sign_agreements.append(
            sum(
                (point[target] > 0) == (values[target] > 0)
                and (point[target] < 0) == (values[target] < 0)
                for target in point
            )
            / len(point)
        )
    worst_task = min(correlations, key=correlations.get)
    return TransferStability(
        len(reports),
        mean(correlations.values()),
        correlations[worst_task],
        mean(sign_agreements),
        worst_task,
    )


def _failure_conditions(
    estimates: Sequence[TargetUncertainty],
    ranking: RankingStability,
    perturbation: SensitivitySummary,
    hyperparameter: SensitivitySummary,
    transfer: TransferStability,
    thresholds: UncertaintyThresholds,
) -> list[FailureCondition]:
    failures = []
    bootstrap_samples = estimates[0].bootstrap_samples if estimates else 0
    if bootstrap_samples == 0:
        failures.append(
            FailureCondition(
                "bootstrap_not_assessed",
                "bootstrap",
                "high",
                "no bootstrap valuation reports were provided",
            )
        )
    elif bootstrap_samples < thresholds.minimum_bootstrap_samples:
        failures.append(
            FailureCondition(
                "bootstrap_samples_insufficient",
                "bootstrap",
                "high",
                "bootstrap sample count is below the declared minimum",
                observed=float(bootstrap_samples),
                threshold=float(thresholds.minimum_bootstrap_samples),
            )
        )
    for estimate in estimates:
        if (
            estimate.relative_interval_width is not None
            and estimate.relative_interval_width
            > thresholds.maximum_relative_interval_width
        ):
            failures.append(
                FailureCondition(
                    "bootstrap_interval_too_wide",
                    "bootstrap",
                    "medium",
                    "bootstrap interval is wide relative to the point estimate",
                    estimate.target_id,
                    estimate.relative_interval_width,
                    thresholds.maximum_relative_interval_width,
                )
            )
        if (
            estimate.sign_stability is not None
            and estimate.sign_stability < thresholds.minimum_sign_stability
        ):
            failures.append(
                FailureCondition(
                    "bootstrap_sign_instability",
                    "bootstrap",
                    "high",
                    "bootstrap estimates frequently change sign",
                    estimate.target_id,
                    estimate.sign_stability,
                    thresholds.minimum_sign_stability,
                )
            )
    if (
        ranking.bootstrap_spearman_mean is not None
        and ranking.bootstrap_spearman_mean < thresholds.minimum_rank_correlation
    ):
        failures.append(
            FailureCondition(
                "bootstrap_ranking_instability",
                "ranking",
                "high",
                "bootstrap valuation rankings are unstable",
                observed=ranking.bootstrap_spearman_mean,
                threshold=thresholds.minimum_rank_correlation,
            )
        )
    if (
        ranking.bootstrap_top_k_overlap_mean is not None
        and ranking.bootstrap_top_k_overlap_mean < thresholds.minimum_top_k_overlap
    ):
        failures.append(
            FailureCondition(
                "bootstrap_top_k_instability",
                "ranking",
                "medium",
                "top-k membership changes across bootstrap reports",
                observed=ranking.bootstrap_top_k_overlap_mean,
                threshold=thresholds.minimum_top_k_overlap,
            )
        )
    failures.extend(_sensitivity_failures(perturbation, thresholds))
    failures.extend(_sensitivity_failures(hyperparameter, thresholds))
    if transfer.tasks == 0:
        failures.append(
            FailureCondition(
                "transfer_not_assessed",
                "transfer",
                "medium",
                "no cross-task valuation reports were provided",
            )
        )
    elif (
        transfer.mean_spearman is not None
        and transfer.mean_spearman < thresholds.minimum_transfer_rank_correlation
    ):
        failures.append(
            FailureCondition(
                "transfer_ranking_instability",
                "transfer",
                "high",
                "valuation ranking does not transfer across tasks",
                observed=transfer.mean_spearman,
                threshold=thresholds.minimum_transfer_rank_correlation,
            )
        )
    return failures


def _sensitivity_failures(
    summary: SensitivitySummary,
    thresholds: UncertaintyThresholds,
) -> list[FailureCondition]:
    if summary.cases == 0:
        return [
            FailureCondition(
                f"{summary.dimension}_not_assessed",
                summary.dimension,
                "medium",
                f"no {summary.dimension} valuation reports were provided",
            )
        ]
    if (
        summary.max_relative_shift is not None
        and summary.max_relative_shift > thresholds.maximum_relative_sensitivity
    ):
        return [
            FailureCondition(
                f"{summary.dimension}_sensitivity_high",
                summary.dimension,
                "high",
                f"valuation is sensitive to {summary.dimension} changes",
                observed=summary.max_relative_shift,
                threshold=thresholds.maximum_relative_sensitivity,
            )
        ]
    return []


def _reliability_score(
    estimates: Sequence[TargetUncertainty],
    ranking: RankingStability,
    perturbation: SensitivitySummary,
    hyperparameter: SensitivitySummary,
    transfer: TransferStability,
) -> float:
    components = []
    assessed_estimates = [
        estimate
        for estimate in estimates
        if estimate.relative_interval_width is not None and estimate.sign_stability is not None
    ]
    if assessed_estimates:
        components.append(
            mean(
                (
                    1 / (1 + estimate.relative_interval_width)
                    + estimate.sign_stability
                )
                / 2
                for estimate in assessed_estimates
            )
        )
    if (
        ranking.bootstrap_spearman_mean is not None
        and ranking.bootstrap_top_k_overlap_mean is not None
    ):
        components.append(
            ((ranking.bootstrap_spearman_mean + 1) / 2 + ranking.bootstrap_top_k_overlap_mean)
            / 2
        )
    for summary in (perturbation, hyperparameter):
        if summary.max_relative_shift is not None:
            components.append(1 / (1 + summary.max_relative_shift))
    if transfer.mean_spearman is not None and transfer.mean_sign_agreement is not None:
        components.append(
            ((transfer.mean_spearman + 1) / 2 + transfer.mean_sign_agreement) / 2
        )
    return max(0.0, min(1.0, mean(components) if components else 0.0))


def _reliability_level(score: float, insufficient: bool) -> ReliabilityLevel:
    if insufficient:
        return ReliabilityLevel.INSUFFICIENT
    if score >= 0.8:
        return ReliabilityLevel.HIGH
    if score >= 0.6:
        return ReliabilityLevel.MEDIUM
    return ReliabilityLevel.LOW


def _summary_dict(summary: SensitivitySummary) -> dict[str, Any]:
    return {
        "cases": summary.cases,
        "mean_relative_shift": summary.mean_relative_shift,
        "max_relative_shift": summary.max_relative_shift,
        "worst_case": summary.worst_case,
        "mean_spearman": summary.mean_spearman,
    }


__all__ = [
    "FailureCondition",
    "RankingStability",
    "ReliabilityLevel",
    "SensitivitySummary",
    "TargetUncertainty",
    "TransferStability",
    "UncertaintyThresholds",
    "ValuationUncertaintyAnalyzer",
    "ValuationUncertaintyEvidence",
    "ValuationUncertaintyReport",
    "analyze_valuation_uncertainty",
    "attach_valuation_uncertainty",
]
