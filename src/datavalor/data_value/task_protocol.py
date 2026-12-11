"""Standard task-utility contracts for task-conditioned data valuation.

The protocol keeps model performance in utility units.  Pricing and monetary
valuation remain separate downstream concerns.  Every metric is normalized to
the same ``[0, 1]`` scale before a contribution method consumes it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, Callable, Mapping, Sequence

from datavalor.core import ComponentSpec, DataProduct, DataReference, RunContext, TaskContext

from .interfaces import ContributionValuator, UtilityFunction
from .models import ContributionReport, ContributionRequest


class UtilityTaskType(str, Enum):
    """Task families supported by the common utility protocol."""

    CLASSIFICATION = "classification"
    REGRESSION = "regression"
    RANKING = "ranking"
    GENERATION = "generation"
    RETRIEVAL = "retrieval"
    PREDICTION = "prediction"
    DECISION_OPTIMIZATION = "decision_optimization"
    BUSINESS_VALUE = "business_value"


class UtilitySplitRole(str, Enum):
    """Role of a fixed data split in a utility experiment."""

    TRAIN = "train"
    VALIDATION = "validation"
    TEST = "test"


class UtilityMetricDirection(str, Enum):
    """Rule used to turn a task metric into comparable utility."""

    HIGHER_IS_BETTER = "higher_is_better"
    LOWER_IS_BETTER = "lower_is_better"
    TARGET_IS_BEST = "target_is_best"


@dataclass(frozen=True)
class UtilityDataSplit:
    """Stable reference to one train, validation, or test split."""

    split_id: str
    role: UtilitySplitRole
    data: DataReference | None = None
    product_id: str | None = None
    members: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.split_id.strip():
            raise ValueError("utility split_id must not be empty")
        if not isinstance(self.role, UtilitySplitRole):
            object.__setattr__(self, "role", UtilitySplitRole(str(self.role)))
        if self.data is None and self.product_id is None and not self.members:
            raise ValueError("utility split must identify data, a product, or members")
        if len(self.members) != len(set(self.members)):
            raise ValueError("utility split members must be unique")

    def to_manifest(self) -> dict[str, Any]:
        return {
            "split_id": self.split_id,
            "role": self.role.value,
            "data": _data_reference_manifest(self.data),
            "product_id": self.product_id,
            "members": list(self.members),
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True)
class UtilityMetricSpec:
    """Metric semantics and a finite range used for normalization."""

    name: str
    direction: UtilityMetricDirection
    lower_bound: float
    upper_bound: float
    weight: float = 1.0
    unit: str = "score"
    target_value: float | None = None
    description: str = ""
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("utility metric name must not be empty")
        if not isinstance(self.direction, UtilityMetricDirection):
            object.__setattr__(self, "direction", UtilityMetricDirection(str(self.direction)))
        numbers = (float(self.lower_bound), float(self.upper_bound), float(self.weight))
        if not all(math.isfinite(value) for value in numbers):
            raise ValueError("utility metric bounds and weight must be finite")
        if self.lower_bound >= self.upper_bound:
            raise ValueError("utility metric lower_bound must be below upper_bound")
        if self.weight < 0:
            raise ValueError("utility metric weight must be non-negative")
        if self.direction is UtilityMetricDirection.TARGET_IS_BEST:
            if self.target_value is None or not math.isfinite(float(self.target_value)):
                raise ValueError("target_is_best utility metric requires a finite target_value")
            if not self.lower_bound <= self.target_value <= self.upper_bound:
                raise ValueError("utility metric target_value must lie within its bounds")

    def normalize(self, value: float) -> float:
        """Map one valid observation to ``[0, 1]`` under this metric's direction."""
        observed = float(value)
        if not math.isfinite(observed):
            raise ValueError(f"{self.name} must be finite")
        if not self.lower_bound <= observed <= self.upper_bound:
            raise ValueError(
                f"{self.name} must be within [{self.lower_bound}, {self.upper_bound}]"
            )
        width = self.upper_bound - self.lower_bound
        if self.direction is UtilityMetricDirection.HIGHER_IS_BETTER:
            return (observed - self.lower_bound) / width
        if self.direction is UtilityMetricDirection.LOWER_IS_BETTER:
            return (self.upper_bound - observed) / width
        target = float(self.target_value)
        distance = max(target - self.lower_bound, self.upper_bound - target)
        return 1.0 if distance == 0 else max(0.0, 1.0 - abs(observed - target) / distance)

    def to_manifest(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "direction": self.direction.value,
            "lower_bound": self.lower_bound,
            "upper_bound": self.upper_bound,
            "weight": self.weight,
            "unit": self.unit,
            "target_value": self.target_value,
            "description": self.description,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True)
class UtilityBaseline:
    """Reference system or selection against which utility gain is measured."""

    baseline_id: str
    description: str
    metric_values: Mapping[str, float] = field(default_factory=dict)
    selection: tuple[str, ...] = ()
    model_ref: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.baseline_id.strip():
            raise ValueError("utility baseline_id must not be empty")
        if not self.description.strip():
            raise ValueError("utility baseline description must not be empty")
        if not self.metric_values and not self.selection:
            raise ValueError("utility baseline requires metric_values or a selection")

    def to_manifest(self) -> dict[str, Any]:
        return {
            "baseline_id": self.baseline_id,
            "description": self.description,
            "metric_values": dict(self.metric_values),
            "selection": list(self.selection),
            "model_ref": self.model_ref,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True)
class UtilityCounterfactual:
    """Named intervention used to interpret an observed utility result."""

    condition_id: str
    intervention: str
    metric_values: Mapping[str, float] = field(default_factory=dict)
    selection: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.condition_id.strip():
            raise ValueError("counterfactual condition_id must not be empty")
        if not self.intervention.strip():
            raise ValueError("counterfactual intervention must not be empty")
        if not self.metric_values and not self.selection:
            raise ValueError("counterfactual requires metric_values or a selection")

    def to_manifest(self) -> dict[str, Any]:
        return {
            "condition_id": self.condition_id,
            "intervention": self.intervention,
            "metric_values": dict(self.metric_values),
            "selection": list(self.selection),
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True)
class TaskUtilityProtocol:
    """Complete, auditable definition of one task-conditioned utility experiment."""

    protocol_id: str
    task_id: str
    task_type: UtilityTaskType
    objective: str
    metrics: tuple[UtilityMetricSpec, ...]
    primary_metric: str
    train_split: UtilityDataSplit
    validation_split: UtilityDataSplit
    baseline: UtilityBaseline
    counterfactuals: tuple[UtilityCounterfactual, ...]
    test_split: UtilityDataSplit | None = None
    target: str | None = None
    constraints: Mapping[str, Any] = field(default_factory=dict)
    metadata: Mapping[str, Any] = field(default_factory=dict)
    version: str = "1.0"

    def __post_init__(self) -> None:
        for name, value in (
            ("protocol_id", self.protocol_id),
            ("task_id", self.task_id),
            ("objective", self.objective),
            ("version", self.version),
        ):
            if not value.strip():
                raise ValueError(f"{name} must not be empty")
        if not isinstance(self.task_type, UtilityTaskType):
            object.__setattr__(self, "task_type", UtilityTaskType(str(self.task_type)))
        if not self.metrics:
            raise ValueError("task utility protocol requires at least one metric")
        names = tuple(metric.name for metric in self.metrics)
        if len(names) != len(set(names)):
            raise ValueError("task utility metric names must be unique")
        if self.primary_metric not in names:
            raise ValueError("primary_metric must name a declared utility metric")
        if sum(metric.weight for metric in self.metrics) <= 0:
            raise ValueError("task utility protocol requires a positive metric weight")
        if self.train_split.role is not UtilitySplitRole.TRAIN:
            raise ValueError("train_split must have role='train'")
        if self.validation_split.role is not UtilitySplitRole.VALIDATION:
            raise ValueError("validation_split must have role='validation'")
        if self.test_split is not None and self.test_split.role is not UtilitySplitRole.TEST:
            raise ValueError("test_split must have role='test'")
        condition_ids = tuple(item.condition_id for item in self.counterfactuals)
        if not condition_ids:
            raise ValueError("task utility protocol requires at least one counterfactual")
        if len(condition_ids) != len(set(condition_ids)):
            raise ValueError("counterfactual condition IDs must be unique")
        _validate_condition_metrics(self.baseline.metric_values, self.metrics, "baseline")
        for condition in self.counterfactuals:
            _validate_condition_metrics(
                condition.metric_values,
                self.metrics,
                f"counterfactual {condition.condition_id}",
            )

    def as_task_context(self) -> TaskContext:
        """Create the existing cross-module task context without losing protocol identity."""
        metadata = {
            **self.metadata,
            "utility_protocol_id": self.protocol_id,
            "utility_protocol_version": self.version,
            "utility_task_type": self.task_type.value,
            "train_split_id": self.train_split.split_id,
            "validation_split_id": self.validation_split.split_id,
            "baseline_id": self.baseline.baseline_id,
            "counterfactual_ids": tuple(item.condition_id for item in self.counterfactuals),
        }
        return TaskContext(
            self.task_id,
            self.objective,
            target=self.target,
            utility_metric=self.primary_metric,
            constraints=self.constraints,
            metadata=metadata,
        )

    def to_manifest(self) -> dict[str, Any]:
        """Return a dependency-free record suitable for artifacts and run manifests."""
        return {
            "protocol_id": self.protocol_id,
            "version": self.version,
            "task_id": self.task_id,
            "task_type": self.task_type.value,
            "objective": self.objective,
            "target": self.target,
            "primary_metric": self.primary_metric,
            "metrics": [metric.to_manifest() for metric in self.metrics],
            "train_split": self.train_split.to_manifest(),
            "validation_split": self.validation_split.to_manifest(),
            "test_split": self.test_split.to_manifest() if self.test_split else None,
            "baseline": self.baseline.to_manifest(),
            "counterfactuals": [item.to_manifest() for item in self.counterfactuals],
            "constraints": dict(self.constraints),
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True)
class TaskUtilityReport:
    """Observed raw metrics and their common-scale utility interpretation."""

    product_id: str
    protocol_id: str
    task_id: str
    task_type: UtilityTaskType
    utility_method: str
    selection: tuple[str, ...]
    metric_values: Mapping[str, float]
    normalized_metrics: Mapping[str, float]
    standardized_utility: float
    baseline_utility: float
    utility_gain: float
    counterfactual_utilities: Mapping[str, float]
    train_split_id: str
    validation_split_id: str
    primary_metric: str
    primary_metric_value: float
    diagnostics: Mapping[str, Any] = field(default_factory=dict)


MetricEvaluator = Callable[
    [DataProduct, tuple[str, ...], TaskUtilityProtocol, RunContext],
    Mapping[str, float],
]


class ProtocolUtilityFunction(UtilityFunction):
    """Adapt task-specific metric execution to the common ``UtilityFunction`` interface."""

    def __init__(
        self,
        protocol: TaskUtilityProtocol,
        evaluator: MetricEvaluator,
        *,
        method_name: str = "protocol_metric_evaluator",
    ) -> None:
        self.protocol = protocol
        self.evaluator = evaluator
        self.method_name = method_name

    @property
    def spec(self) -> ComponentSpec:
        return ComponentSpec(
            "utility.standardized_task",
            "1.0.0",
            "data_value",
            "utility_function",
            capabilities=("task_protocol", "baseline", "counterfactual", "normalized"),
        )

    def score(
        self,
        product: DataProduct,
        selection: tuple[str, ...],
        task: TaskContext,
        context: RunContext,
    ) -> float:
        self._validate_task(task)
        _, normalized = self._evaluate_metrics(product, tuple(selection), context)
        return self._aggregate(normalized)

    def evaluate(
        self,
        product: DataProduct,
        selection: tuple[str, ...],
        context: RunContext,
    ) -> TaskUtilityReport:
        """Evaluate one selection together with its declared reference conditions."""
        selected = tuple(str(item) for item in selection)
        values, normalized = self._evaluate_metrics(product, selected, context)
        observed_utility = self._aggregate(normalized)
        baseline_utility = self._condition_utility(
            product,
            self.protocol.baseline.metric_values,
            self.protocol.baseline.selection,
            context,
        )
        counterfactuals = {
            condition.condition_id: self._condition_utility(
                product,
                condition.metric_values,
                condition.selection,
                context,
            )
            for condition in self.protocol.counterfactuals
        }
        return TaskUtilityReport(
            product.product_id,
            self.protocol.protocol_id,
            self.protocol.task_id,
            self.protocol.task_type,
            self.method_name,
            selected,
            values,
            normalized,
            observed_utility,
            baseline_utility,
            observed_utility - baseline_utility,
            counterfactuals,
            self.protocol.train_split.split_id,
            self.protocol.validation_split.split_id,
            self.protocol.primary_metric,
            values[self.protocol.primary_metric],
            diagnostics={
                "run_id": context.run_id,
                "utility_scale": (0.0, 1.0),
                "baseline_id": self.protocol.baseline.baseline_id,
            },
        )

    def _validate_task(self, task: TaskContext) -> None:
        if task.task_id != self.protocol.task_id:
            raise ValueError(
                f"task {task.task_id!r} does not match protocol task {self.protocol.task_id!r}"
            )
        declared_protocol = task.metadata.get("utility_protocol_id")
        if declared_protocol not in {None, self.protocol.protocol_id}:
            raise ValueError("task utility_protocol_id does not match the utility function")

    def _evaluate_metrics(
        self,
        product: DataProduct,
        selection: tuple[str, ...],
        context: RunContext,
    ) -> tuple[dict[str, float], dict[str, float]]:
        values = dict(self.evaluator(product, selection, self.protocol, context))
        return self._normalize(values)

    def _normalize(
        self,
        values: Mapping[str, float],
    ) -> tuple[dict[str, float], dict[str, float]]:
        declared = {metric.name: metric for metric in self.protocol.metrics}
        missing = sorted(set(declared) - set(values))
        if missing:
            raise ValueError(f"missing declared utility metrics: {', '.join(missing)}")
        unexpected = sorted(set(values) - set(declared))
        if unexpected:
            raise ValueError(f"undeclared utility metrics: {', '.join(unexpected)}")
        raw = {name: float(values[name]) for name in declared}
        normalized = {name: metric.normalize(raw[name]) for name, metric in declared.items()}
        return raw, normalized

    def _aggregate(self, normalized: Mapping[str, float]) -> float:
        denominator = sum(metric.weight for metric in self.protocol.metrics)
        return sum(
            metric.weight * normalized[metric.name] for metric in self.protocol.metrics
        ) / denominator

    def _condition_utility(
        self,
        product: DataProduct,
        metric_values: Mapping[str, float],
        selection: tuple[str, ...],
        context: RunContext,
    ) -> float:
        if metric_values:
            _, normalized = self._normalize(metric_values)
        else:
            _, normalized = self._evaluate_metrics(product, tuple(selection), context)
        return self._aggregate(normalized)


@dataclass(frozen=True)
class ComparableContribution:
    """One attributed value expressed on the protocol's common utility scale."""

    protocol_id: str
    task_type: UtilityTaskType
    method: str
    target_id: str
    utility_contribution: float
    share_of_game_gain: float | None


@dataclass(frozen=True)
class ContributionMethodComparison:
    """Efficiency summary for one contribution method."""

    method: str
    attributed_utility: float
    efficiency_gap: float
    converged: bool | None
    utility_calls: int | None


@dataclass(frozen=True)
class ContributionUtilityComparison:
    """Comparable view of multiple valuation methods under one task protocol."""

    protocol_id: str
    task_id: str
    task_type: UtilityTaskType
    utility_scale: tuple[float, float]
    declared_baseline_utility: float
    game_baseline_utility: float
    full_utility: float
    game_utility_gain: float
    methods: tuple[ContributionMethodComparison, ...]
    rows: tuple[ComparableContribution, ...]


def value_contributions_under_protocol(
    valuator: ContributionValuator,
    request: ContributionRequest,
    utility: ProtocolUtilityFunction,
    context: RunContext,
) -> ContributionReport:
    """Run any contribution valuator and attach the protocol identity to its report."""
    utility._validate_task(request.task)
    report = valuator.value_contributions(request, utility, context)
    diagnostics = {
        **report.diagnostics,
        "utility_protocol_id": utility.protocol.protocol_id,
        "utility_protocol_version": utility.protocol.version,
        "task_type": utility.protocol.task_type.value,
        "utility_scale": (0.0, 1.0),
        "train_split_id": utility.protocol.train_split.split_id,
        "validation_split_id": utility.protocol.validation_split.split_id,
        "baseline_id": utility.protocol.baseline.baseline_id,
        "counterfactual_ids": tuple(
            condition.condition_id for condition in utility.protocol.counterfactuals
        ),
    }
    return replace(report, diagnostics=diagnostics)


def compare_contribution_reports(
    reports: Sequence[ContributionReport],
    *,
    utility: ProtocolUtilityFunction,
    request: ContributionRequest,
    context: RunContext,
) -> ContributionUtilityComparison:
    """Compare attribution methods using normalized utility and efficiency gap."""
    if not reports:
        raise ValueError("at least one contribution report is required")
    method_names = tuple(report.method for report in reports)
    if len(method_names) != len(set(method_names)):
        raise ValueError("contribution report methods must be unique")
    selected = tuple(unit.target_id for unit in request.units)
    observed = utility.evaluate(request.product, selected, context)
    game_baseline = utility.score(request.product, (), request.task, context)
    game_gain = observed.standardized_utility - game_baseline
    method_summaries = []
    rows = []
    for report in reports:
        if report.product_id != request.product.product_id:
            raise ValueError("contribution report product does not match the request")
        report_protocol = report.diagnostics.get("utility_protocol_id")
        if report_protocol is None:
            raise ValueError("contribution report does not declare the utility protocol")
        if report_protocol != utility.protocol.protocol_id:
            raise ValueError("contribution report uses a different utility protocol")
        attributed = 0.0
        for contribution in report.contributions:
            if contribution.unit != "utility":
                raise ValueError("contribution reports must use utility units")
            value = float(contribution.value)
            if not math.isfinite(value):
                raise ValueError("utility contributions must be finite")
            attributed += value
            rows.append(
                ComparableContribution(
                    utility.protocol.protocol_id,
                    utility.protocol.task_type,
                    report.method,
                    contribution.target_id,
                    value,
                    value / game_gain if game_gain else None,
                )
            )
        method_summaries.append(
            ContributionMethodComparison(
                report.method,
                attributed,
                attributed - game_gain,
                report.converged,
                report.utility_calls,
            )
        )
    return ContributionUtilityComparison(
        utility.protocol.protocol_id,
        utility.protocol.task_id,
        utility.protocol.task_type,
        (0.0, 1.0),
        observed.baseline_utility,
        game_baseline,
        observed.standardized_utility,
        game_gain,
        tuple(method_summaries),
        tuple(rows),
    )


def _validate_condition_metrics(
    values: Mapping[str, float],
    metrics: tuple[UtilityMetricSpec, ...],
    label: str,
) -> None:
    if not values:
        return
    declared = {metric.name: metric for metric in metrics}
    declared_names = tuple(declared)
    missing = sorted(set(declared_names) - set(values))
    unexpected = sorted(set(values) - set(declared_names))
    if missing:
        raise ValueError(f"{label} is missing utility metrics: {', '.join(missing)}")
    if unexpected:
        raise ValueError(f"{label} has undeclared utility metrics: {', '.join(unexpected)}")
    for name, metric in declared.items():
        metric.normalize(values[name])


def _data_reference_manifest(reference: DataReference | None) -> dict[str, Any] | None:
    if reference is None:
        return None
    return {
        "uri": reference.uri,
        "format": reference.format,
        "media_type": reference.media_type,
        "checksum": reference.checksum,
        "schema_ref": reference.schema_ref,
        "record_count": reference.record_count,
        "metadata": dict(reference.metadata),
    }


__all__ = [
    "ComparableContribution",
    "ContributionMethodComparison",
    "ContributionUtilityComparison",
    "ProtocolUtilityFunction",
    "TaskUtilityProtocol",
    "TaskUtilityReport",
    "UtilityBaseline",
    "UtilityCounterfactual",
    "UtilityDataSplit",
    "UtilityMetricDirection",
    "UtilityMetricSpec",
    "UtilitySplitRole",
    "UtilityTaskType",
    "compare_contribution_reports",
    "value_contributions_under_protocol",
]
