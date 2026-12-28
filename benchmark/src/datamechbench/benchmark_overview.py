"""Human- and machine-readable overview derived from the benchmark contract."""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Mapping

from .benchmark_definition import BenchmarkDefinition, MetricContract
from .catalog import load_catalog
from .models import MethodSpec
from .registry import MethodRegistry


def metric_eligibility(
    spec: MethodSpec,
    metric: MetricContract,
    available_evidence: Iterable[str],
) -> dict[str, Any]:
    """Return a conjunctive eligibility decision with explicit missing inputs."""

    missing_capabilities = sorted(set(metric.required_capabilities) - set(spec.capabilities))
    missing_evidence = sorted(set(metric.required_evidence) - set(available_evidence))
    return {
        "status": "eligible" if not missing_capabilities and not missing_evidence else "ineligible",
        "missing_capabilities": missing_capabilities,
        "missing_evidence": missing_evidence,
    }


def _reason(decision: Mapping[str, Any]) -> str:
    parts = []
    if decision["missing_capabilities"]:
        parts.append("missing_capabilities:" + ",".join(decision["missing_capabilities"]))
    if decision["missing_evidence"]:
        parts.append("missing_evidence:" + ",".join(decision["missing_evidence"]))
    return ";".join(parts) or "eligible"


def build_overview(
    definition: BenchmarkDefinition,
    registry: MethodRegistry,
    cases: Mapping[str, tuple[Any, ...]],
) -> dict[str, Any]:
    catalog = load_catalog()
    tracks: dict[str, Any] = {}
    for track, task in definition.tasks.items():
        specs = {spec.method_id: spec for spec in registry.specs(track)}
        extended_specs = [specs[method_id] for method_id in task.extended_method_ids]
        role_counts = Counter(spec.role for spec in extended_specs)
        methods = []
        for spec in extended_specs:
            source = catalog.get(spec.method_id, {})
            methods.append(
                {
                    "method_id": spec.method_id,
                    "tier": "reference" if spec.method_id in task.reference_method_ids else "extended",
                    "role": spec.role,
                    "provenance_kind": source.get("provenance_kind", spec.provenance_kind),
                    "implementation_kind": source.get("implementation_kind", spec.implementation_kind),
                    "supported_case_types": sorted(spec.supported_case_types),
                    "capabilities": sorted(spec.capabilities),
                }
            )

        metric_contracts = {
            metric.metric_id: metric
            for metric in (*task.primary_metrics, *task.guardrail_metrics)
        }
        settings = []
        for setting in task.representative_settings:
            compatible = [
                spec
                for spec in extended_specs
                if set(spec.supported_case_types).intersection(setting.case_types)
            ]
            metric_rows: dict[str, Any] = {}
            for metric_id, metric in metric_contracts.items():
                decisions = [
                    metric_eligibility(spec, metric, setting.evaluator_evidence)
                    for spec in compatible
                ]
                reasons = Counter(
                    _reason(decision)
                    for decision in decisions
                    if decision["status"] == "ineligible"
                )
                metric_rows[metric_id] = {
                    "eligible_method_count": sum(
                        decision["status"] == "eligible" for decision in decisions
                    ),
                    "ineligible_method_count": sum(
                        decision["status"] == "ineligible" for decision in decisions
                    ),
                    "reason_counts": dict(sorted(reasons.items())),
                }
            primary_eligible = 0
            for spec in compatible:
                if all(
                    metric_eligibility(
                        spec, metric_contracts[metric_id], setting.evaluator_evidence
                    )["status"]
                    == "eligible"
                    for metric_id in setting.primary_metric_ids
                ):
                    primary_eligible += 1
            setting_case_count = sum(
                case.case_type in setting.case_types
                and str(case.metadata.get("benchmark_setting", "")) == setting.setting_id
                for case in cases[track]
            )
            settings.append(
                {
                    "setting_id": setting.setting_id,
                    "purpose": setting.purpose,
                    "case_types": list(setting.case_types),
                    "case_count": setting_case_count,
                    "primary_metric_ids": list(setting.primary_metric_ids),
                    "primary_eligible_method_count": primary_eligible,
                    "metric_eligibility": metric_rows,
                }
            )

        tracks[track] = {
            "task_id": task.task_id,
            "decision_question": task.decision_question,
            "comparison_scope": task.comparison_scope,
            "method_counts": {
                "reference": len(task.reference_method_ids),
                "extended": len(task.extended_method_ids),
                "method": role_counts.get("method", 0),
                "baseline": role_counts.get("baseline", 0),
                "oracle": role_counts.get("oracle", 0),
            },
            "methods": methods,
            "settings": settings,
            "primary_metrics": [metric.metric_id for metric in task.primary_metrics],
            "guardrail_metrics": [metric.metric_id for metric in task.guardrail_metrics],
            "structural_axes": [
                {"axis_id": axis.axis_id, "parameter": axis.parameter, "question": axis.question}
                for axis in task.structural_axes
            ],
            "scope_limits": list(task.scope_limits),
        }

    return {
        "schema_version": "1.0",
        "benchmark_id": definition.benchmark_id,
        "central_claim": definition.central_claim,
        "comparison_unit": definition.comparison_unit,
        "research_object": definition.research_object,
        "evaluation_subject": definition.evaluation_subject,
        "cross_track_ranking": definition.cross_track_ranking,
        "summary": {
            "task_count": len(tracks),
            "evaluation_dimension_count": len(definition.evaluation_dimensions),
            "reference_method_count": sum(len(task.reference_method_ids) for task in definition.tasks.values()),
            "extended_method_count": sum(len(task.extended_method_ids) for task in definition.tasks.values()),
            "representative_setting_count": sum(len(task.representative_settings) for task in definition.tasks.values()),
        },
        "evaluation_dimensions": [
            {"dimension_id": item.dimension_id, "description": item.description}
            for item in definition.evaluation_dimensions
        ],
        "tracks": tracks,
    }


def render_overview_markdown(overview: Mapping[str, Any]) -> str:
    lines = [
        "# DataMechBench benchmark overview",
        "",
        str(overview["central_claim"]),
        "",
        "Research object: " + str(overview["research_object"]),
        "",
        "Evaluation subject: " + str(overview["evaluation_subject"]),
        "",
        "No cross-track composite ranking is defined; each track answers a different decision question.",
        "",
        "| Track | Reference | Extended | Settings |",
        "|---|---:|---:|---:|",
    ]
    for track, item in overview["tracks"].items():
        counts = item["method_counts"]
        lines.append(
            f"| {track} | {counts['reference']} | {counts['extended']} | {len(item['settings'])} |"
        )
    for track, item in overview["tracks"].items():
        lines.extend(
            [
                "",
                f"## {track}: {item['task_id']}",
                "",
                item["decision_question"],
                "",
                f"Comparison scope: {item['comparison_scope']}",
                "",
                "| Setting | Cases | Primary metrics | Eligible methods |",
                "|---|---:|---|---:|",
            ]
        )
        for setting in item["settings"]:
            lines.append(
                f"| {setting['setting_id']} | {setting['case_count']} | "
                f"{', '.join(setting['primary_metric_ids'])} | "
                f"{setting['primary_eligible_method_count']} |"
            )
        lines.extend(
            [
                "",
                "Methods: " + ", ".join(method["method_id"] for method in item["methods"]),
                "",
                "Guardrails: " + ", ".join(item["guardrail_metrics"]),
                "",
                "Scope limits:",
                *[f"- {value}" for value in item["scope_limits"]],
            ]
        )
    return "\n".join(lines) + "\n"


__all__ = ["build_overview", "metric_eligibility", "render_overview_markdown"]

