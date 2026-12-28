"""Public task, comparison, and evidence contract for DataMechBench."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import yaml

from .expectations import load_metric_definitions
from .headline_suite import TRACKS, load_headline_suite
from .registry import MethodRegistry
from .resources import resource_path

DEFAULT_BENCHMARK_DEFINITION = resource_path("catalog", "benchmark_definition.yaml")
REQUIRED_DIMENSIONS = frozenset(
    {
        "decision_performance",
        "economic_constraints",
        "strategic_evidence",
        "privacy_evidence",
        "security_robustness",
        "structural_response",
        "resource_use",
        "provenance",
    }
)


@dataclass
class EvaluationDimension:
    dimension_id: str
    description: str


@dataclass
class MetricContract:
    metric_id: str
    required_capabilities: tuple[str, ...]
    required_evidence: tuple[str, ...]
    interpretation: str


@dataclass
class RepresentativeSetting:
    setting_id: str
    case_types: tuple[str, ...]
    primary_metric_ids: tuple[str, ...]
    evaluator_evidence: tuple[str, ...]
    purpose: str


@dataclass
class StructuralAxis:
    axis_id: str
    parameter: str
    question: str


@dataclass
class BenchmarkTask:
    track: str
    task_id: str
    decision_question: str
    comparison_scope: str
    case_types: tuple[str, ...]
    required_outcome_fields: tuple[str, ...]
    evaluator_evidence: tuple[str, ...]
    representative_settings: list[RepresentativeSetting]
    primary_metrics: list[MetricContract]
    guardrail_metrics: list[MetricContract]
    structural_axes: list[StructuralAxis]
    reference_method_ids: tuple[str, ...]
    extended_method_ids: tuple[str, ...]
    scope_limits: tuple[str, ...]


@dataclass
class BenchmarkDefinition:
    schema_version: str
    benchmark_id: str
    title: str
    central_claim: str
    comparison_unit: str
    research_object: str
    evaluation_subject: str
    cross_track_ranking: str
    evaluation_dimensions: list[EvaluationDimension]
    tasks: dict[str, BenchmarkTask]


def _strings(value: Any, label: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{label} must be a non-empty list")
    values = tuple(str(item).strip() for item in value)
    if any(not item for item in values) or len(set(values)) != len(values):
        raise ValueError(f"{label} must contain unique non-empty strings")
    return values


def _text(value: Any, label: str) -> str:
    result = str(value or "").strip()
    if not result:
        raise ValueError(f"{label} must be non-empty")
    return result


def _metric(item: Mapping[str, Any], label: str) -> MetricContract:
    capabilities = tuple(str(value) for value in item.get("required_capabilities", ()))
    evidence = tuple(str(value) for value in item.get("required_evidence", ()))
    return MetricContract(
        metric_id=_text(item.get("metric_id"), f"{label}.metric_id"),
        required_capabilities=capabilities,
        required_evidence=evidence,
        interpretation=_text(item.get("interpretation"), f"{label}.interpretation"),
    )


def load_benchmark_definition(
    path: str | Path = DEFAULT_BENCHMARK_DEFINITION,
) -> BenchmarkDefinition:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    dimensions = [
        EvaluationDimension(
            _text(item.get("dimension_id"), "evaluation_dimensions.dimension_id"),
            _text(item.get("description"), "evaluation_dimensions.description"),
        )
        for item in raw.get("evaluation_dimensions", ())
    ]
    tasks: dict[str, BenchmarkTask] = {}
    for track, item in (raw.get("tasks") or {}).items():
        settings = [
            RepresentativeSetting(
                setting_id=_text(value.get("setting_id"), f"tasks.{track}.setting_id"),
                case_types=_strings(value.get("case_types"), f"tasks.{track}.setting.case_types"),
                primary_metric_ids=_strings(
                    value.get("primary_metric_ids"),
                    f"tasks.{track}.setting.primary_metric_ids",
                ),
                evaluator_evidence=_strings(
                    value.get("evaluator_evidence"),
                    f"tasks.{track}.setting.evaluator_evidence",
                ),
                purpose=_text(value.get("purpose"), f"tasks.{track}.setting.purpose"),
            )
            for value in item.get("representative_settings", ())
        ]
        axes = [
            StructuralAxis(
                axis_id=_text(value.get("axis_id"), f"tasks.{track}.axis_id"),
                parameter=_text(value.get("parameter"), f"tasks.{track}.parameter"),
                question=_text(value.get("question"), f"tasks.{track}.axis.question"),
            )
            for value in item.get("structural_axes", ())
        ]
        tasks[str(track)] = BenchmarkTask(
            track=str(track),
            task_id=_text(item.get("task_id"), f"tasks.{track}.task_id"),
            decision_question=_text(item.get("decision_question"), f"tasks.{track}.decision_question"),
            comparison_scope=_text(item.get("comparison_scope"), f"tasks.{track}.comparison_scope"),
            case_types=_strings(item.get("case_types"), f"tasks.{track}.case_types"),
            required_outcome_fields=_strings(item.get("required_outcome_fields"), f"tasks.{track}.required_outcome_fields"),
            evaluator_evidence=_strings(item.get("evaluator_evidence"), f"tasks.{track}.evaluator_evidence"),
            representative_settings=settings,
            primary_metrics=[_metric(value, f"tasks.{track}.primary_metrics") for value in item.get("primary_metrics", ())],
            guardrail_metrics=[_metric(value, f"tasks.{track}.guardrail_metrics") for value in item.get("guardrail_metrics", ())],
            structural_axes=axes,
            reference_method_ids=_strings(item.get("reference_method_ids"), f"tasks.{track}.reference_method_ids"),
            extended_method_ids=_strings(item.get("extended_method_ids"), f"tasks.{track}.extended_method_ids"),
            scope_limits=_strings(item.get("scope_limits"), f"tasks.{track}.scope_limits"),
        )
    return BenchmarkDefinition(
        schema_version=_text(raw.get("schema_version"), "schema_version"),
        benchmark_id=_text(raw.get("benchmark_id"), "benchmark_id"),
        title=_text(raw.get("title"), "title"),
        central_claim=_text(raw.get("central_claim"), "central_claim"),
        comparison_unit=_text(raw.get("comparison_unit"), "comparison_unit"),
        research_object=_text(raw.get("research_object"), "research_object"),
        evaluation_subject=_text(raw.get("evaluation_subject"), "evaluation_subject"),
        cross_track_ranking=_text(raw.get("cross_track_ranking"), "cross_track_ranking"),
        evaluation_dimensions=dimensions,
        tasks=tasks,
    )


def validate_benchmark_definition(
    definition: BenchmarkDefinition,
    registry: MethodRegistry,
    cases: Mapping[str, tuple[Any, ...]],
) -> None:
    if definition.schema_version != "1.0":
        raise ValueError("unsupported benchmark definition schema_version")
    if definition.cross_track_ranking != "prohibited":
        raise ValueError("cross-track ranking must remain prohibited")
    if tuple(definition.tasks) != TRACKS:
        raise ValueError("benchmark definition must contain valuation, procurement, and trading in order")
    dimensions = {item.dimension_id for item in definition.evaluation_dimensions}
    if dimensions != REQUIRED_DIMENSIONS or len(dimensions) != len(definition.evaluation_dimensions):
        raise ValueError("benchmark definition must contain the eight unique evaluation dimensions")

    metrics = load_metric_definitions()
    headline = load_headline_suite()
    for track, task in definition.tasks.items():
        specs = {spec.method_id: spec for spec in registry.specs(track)}
        available_case_types = {case.case_type for case in cases.get(track, ())}
        available_settings = {
            str(case.metadata.get("benchmark_setting", "")) for case in cases.get(track, ())
        }
        if task.reference_method_ids != headline.flagships[track].method_ids:
            raise ValueError(f"{track} reference methods drift from headline suite")
        if len(task.extended_method_ids) < 10:
            raise ValueError(f"{track} extended suite must contain at least 10 methods")
        if not set(task.reference_method_ids) <= set(task.extended_method_ids):
            raise ValueError(f"{track} extended suite must contain every reference method")
        for case_type in task.case_types:
            if case_type not in available_case_types:
                raise ValueError(f"{track} unknown case type: {case_type}")
        for method_id in task.extended_method_ids:
            if method_id not in specs:
                raise ValueError(f"{track} unknown method: {method_id}")
            if not specs[method_id].supported_case_types.intersection(task.case_types):
                raise ValueError(f"{track}/{method_id} is incompatible with declared task case types")
        if not task.primary_metrics or not task.guardrail_metrics or not task.structural_axes:
            raise ValueError(f"{track} requires primary metrics, guardrails, and structural axes")
        for metric in (*task.primary_metrics, *task.guardrail_metrics):
            definition_item = metrics.get(metric.metric_id)
            if definition_item is None:
                raise ValueError(f"{track} unknown metric: {metric.metric_id}")
            compatible_tracks = {track, "all"}
            if track in {"procurement", "trading"}:
                compatible_tracks.add("market")
            if definition_item.track not in compatible_tracks:
                raise ValueError(f"{track} metric belongs to {definition_item.track}: {metric.metric_id}")
        if len(task.representative_settings) < 2:
            raise ValueError(f"{track} requires at least two representative settings")
        for setting in task.representative_settings:
            if setting.setting_id not in available_settings:
                raise ValueError(f"{track} unknown setting: {setting.setting_id}")
            if not set(setting.case_types) <= available_case_types:
                unknown = sorted(set(setting.case_types) - available_case_types)[0]
                raise ValueError(f"{track} unknown case type: {unknown}")
            actual_types = {
                case.case_type
                for case in cases[track]
                if str(case.metadata.get("benchmark_setting", "")) == setting.setting_id
            }
            if not set(setting.case_types) <= actual_types:
                raise ValueError(f"{track}/{setting.setting_id} declares unavailable case types")
            primary_ids = {metric.metric_id for metric in task.primary_metrics}
            if not set(setting.primary_metric_ids) <= primary_ids:
                raise ValueError(f"{track}/{setting.setting_id} declares a non-primary metric")
            if not set(setting.evaluator_evidence) <= set(task.evaluator_evidence):
                raise ValueError(f"{track}/{setting.setting_id} declares unknown evaluator evidence")


__all__ = [
    "BenchmarkDefinition",
    "BenchmarkTask",
    "DEFAULT_BENCHMARK_DEFINITION",
    "EvaluationDimension",
    "MetricContract",
    "RepresentativeSetting",
    "StructuralAxis",
    "load_benchmark_definition",
    "validate_benchmark_definition",
]

