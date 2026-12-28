"""Case-matrix and constraint-aware Pareto artifacts for privacy/security boards."""

from __future__ import annotations

import csv
import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, Mapping

import numpy as np

from .metrics import MetricValue
from .models import BenchmarkResult
from .privacy_security_catalog import PrivacySecurityCatalog, load_privacy_security_catalog


@dataclass(frozen=True)
class PrivacySecurityCaseRow:
    track: str
    setting: str
    case_id: str
    case_type: str
    regime: str
    independent_block: str
    threat_model_id: str
    protected_object: str
    method_count: int
    completed_method_count: int
    observation_count: int
    metric_count: int


@dataclass(frozen=True)
class PrivacySecurityFrontierRow:
    board: str
    panel_id: str
    method_id: str
    case_count: int
    coverage_ratio: float
    constraint_status: str
    eligible: bool
    on_frontier: bool
    axis_values_json: str
    dominated_by: str


def _numeric_metric(result: BenchmarkResult, metric_id: str) -> float | None:
    value = result.metrics.get(metric_id)
    if isinstance(value, MetricValue):
        if not value.applicable:
            return None
        value = value.value
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    return numeric if math.isfinite(numeric) else None


def build_privacy_security_case_matrix(
    results: Iterable[BenchmarkResult],
    catalog: PrivacySecurityCatalog | None = None,
    expected_cases: Mapping[tuple[str, str], frozenset[str]] | None = None,
) -> tuple[PrivacySecurityCaseRow, ...]:
    catalog = catalog or load_privacy_security_catalog()
    admitted = {
        (panel.track, panel.setting, entry.method_id)
        for panel in catalog.panels.values()
        for entry in catalog.entries
        if entry.panel_id == panel.panel_id
        and entry.status != "catalogued_requires_setting"
    }
    grouped: dict[tuple[str, str, str], list[BenchmarkResult]] = {}
    for result in results:
        setting = str(result.metadata.get("benchmark_setting", ""))
        if not setting or (result.track, setting, result.method_id) not in admitted:
            continue
        grouped.setdefault((result.track, setting, result.case_id), []).append(result)
    if expected_cases is not None:
        panel_settings = {
            (panel.track, panel.setting) for panel in catalog.panels.values()
        }
        for (track, setting), case_ids in expected_cases.items():
            if (track, setting) not in panel_settings:
                continue
            for case_id in case_ids:
                grouped.setdefault((track, setting, case_id), [])
    rows = []
    for (track, setting, case_id), group in sorted(grouped.items()):
        first = group[0] if group else None
        rows.append(
            PrivacySecurityCaseRow(
                track=track,
                setting=setting,
                case_id=case_id,
                case_type=str(first.metadata.get("case_type", "")) if first else "",
                regime=(
                    str(first.metadata.get("regime", first.metadata.get("cost_data_correlation", "")))
                    if first
                    else ""
                ),
                independent_block=str(first.metadata.get("independent_block", "")) if first else "",
                threat_model_id=str(first.metadata.get("threat_model_id", "")) if first else "",
                protected_object=str(first.metadata.get("protected_object", "")) if first else "",
                method_count=len({result.method_id for result in group}),
                completed_method_count=len(
                    {result.method_id for result in group if result.status == "completed"}
                ),
                observation_count=sum(result.status == "completed" for result in group),
                metric_count=len({metric for result in group for metric in result.metrics}),
            )
        )
    return tuple(rows)


def _dominates(
    left: dict[str, float], right: dict[str, float], axes: tuple[tuple[str, str], ...]
) -> bool:
    weak = []
    strict = []
    for metric_id, direction in axes:
        if direction == "minimize":
            weak.append(left[metric_id] <= right[metric_id])
            strict.append(left[metric_id] < right[metric_id])
        else:
            weak.append(left[metric_id] >= right[metric_id])
            strict.append(left[metric_id] > right[metric_id])
    return all(weak) and any(strict)


def build_privacy_security_frontiers(
    results: Iterable[BenchmarkResult],
    catalog: PrivacySecurityCatalog | None = None,
    expected_cases: Mapping[tuple[str, str], frozenset[str]] | None = None,
    expected_cells: Mapping[
        tuple[str, ...], frozenset[tuple[str, int]]
    ] | None = None,
) -> tuple[PrivacySecurityFrontierRow, ...]:
    catalog = catalog or load_privacy_security_catalog()
    materialized = tuple(results)
    rows: list[PrivacySecurityFrontierRow] = []
    for panel in catalog.panels.values():
        if not panel.frontier_axes or panel.execution_status != "executable":
            continue
        panel_results = tuple(
            result
            for result in materialized
            if result.track == panel.track
            and result.metadata.get("benchmark_setting") == panel.setting
        )
        panel_expected_cases = (
            set(expected_cases.get((panel.track, panel.setting), frozenset()))
            if expected_cases is not None
            else {result.case_id for result in panel_results}
        )
        if not panel_expected_cases:
            continue
        entries = {
            entry.method_id: entry
            for entry in catalog.entries
            if entry.panel_id == panel.panel_id
            and entry.role == "primary_method"
            and entry.status == "executable_primary"
        }
        interim: dict[str, tuple[dict[str, float], float, str, bool, int]] = {}
        for method_id in entries:
            selected = tuple(result for result in panel_results if result.method_id == method_id)
            if expected_cells is not None:
                panel_expected_cells = set(
                    expected_cells.get(
                        (panel.track, panel.setting, method_id),
                        expected_cells.get((panel.track, panel.setting), frozenset()),
                    )
                )
            else:
                seeds = {int(result.seed) for result in selected} or {0}
                panel_expected_cells = {
                    (case_id, seed)
                    for case_id in panel_expected_cases
                    for seed in seeds
                }
            if panel_expected_cases and not panel_expected_cells:
                panel_expected_cells = {
                    (case_id, 0) for case_id in panel_expected_cases
                }
            completed_cells = {
                (result.case_id, int(result.seed))
                for result in selected
                if result.status == "completed"
            }
            coverage = (
                len(completed_cells & panel_expected_cells) / len(panel_expected_cells)
                if panel_expected_cells
                else 0.0
            )
            values = {}
            for metric_id, _ in panel.frontier_axes:
                by_cell: dict[tuple[str, int], float] = {}
                for result in selected:
                    value = _numeric_metric(result, metric_id)
                    if value is not None:
                        by_cell[(result.case_id, int(result.seed))] = value
                if panel_expected_cells <= set(by_cell):
                    values[metric_id] = float(np.mean([by_cell[cell] for cell in panel_expected_cells]))
            constraints_ok = True
            constraint_status = "pass"
            for metric_id, operator, threshold in panel.hard_constraints:
                by_cell: dict[tuple[str, int], float] = {}
                for result in selected:
                    value = _numeric_metric(result, metric_id)
                    if value is not None:
                        by_cell[(result.case_id, int(result.seed))] = value
                if not panel_expected_cells <= set(by_cell):
                    constraints_ok = False
                    constraint_status = f"missing:{metric_id}"
                    break
                measured = [
                    by_cell[cell] for cell in panel_expected_cells
                ]
                aggregate = max(measured) if operator == "<=" else min(measured)
                if (operator == "<=" and aggregate > threshold) or (
                    operator == ">=" and aggregate < threshold
                ):
                    constraints_ok = False
                    constraint_status = f"fail:{metric_id}"
                    break
            eligible = (
                bool(panel_expected_cases)
                and coverage == 1.0
                and len(values) == len(panel.frontier_axes)
                and constraints_ok
            )
            interim[method_id] = (
                values,
                coverage,
                constraint_status,
                eligible,
                len({case_id for case_id, _ in completed_cells}),
            )
        comparative_panel = sum(item[3] for item in interim.values()) >= panel.minimum_ranked_methods
        for method_id, (values, coverage, constraint_status, eligible, case_count) in interim.items():
            panel_eligible = eligible and comparative_panel
            dominators = sorted(
                other
                for other, (other_values, _, _, other_eligible, _) in interim.items()
                if panel_eligible
                and other_eligible
                and other != method_id
                and _dominates(other_values, values, panel.frontier_axes)
            )
            rows.append(
                PrivacySecurityFrontierRow(
                    board=panel.board,
                    panel_id=panel.panel_id,
                    method_id=method_id,
                    case_count=case_count,
                    coverage_ratio=coverage,
                    constraint_status=(
                        "evidence_only_sparse_panel"
                        if not comparative_panel
                        else constraint_status
                    ),
                    eligible=panel_eligible,
                    on_frontier=panel_eligible and not dominators,
                    axis_values_json=json.dumps(values, sort_keys=True),
                    dominated_by=";".join(dominators),
                )
            )
    return tuple(rows)


def _write_csv(path: Path, rows, fields) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(asdict(row) for row in rows)


def write_privacy_security_frontier_artifacts(
    results: Iterable[BenchmarkResult],
    output_dir: str | Path,
    expected_cases: Mapping[tuple[str, str], frozenset[str]] | None = None,
    expected_cells: Mapping[
        tuple[str, ...], frozenset[tuple[str, int]]
    ] | None = None,
) -> tuple[Path, Path, Path, Path]:
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    materialized = tuple(results)
    cases = build_privacy_security_case_matrix(
        materialized, expected_cases=expected_cases
    )
    frontiers = build_privacy_security_frontiers(
        materialized, expected_cases=expected_cases, expected_cells=expected_cells
    )
    case_csv = destination / "privacy_security_case_matrix.csv"
    frontier_csv = destination / "privacy_security_frontier.csv"
    _write_csv(case_csv, cases, tuple(PrivacySecurityCaseRow.__dataclass_fields__))
    _write_csv(frontier_csv, frontiers, tuple(PrivacySecurityFrontierRow.__dataclass_fields__))
    case_md = destination / "privacy_security_case_matrix.md"
    case_lines = ["# Privacy/Security Case Matrix", "", "| setting | case | threat model | regime | methods | completed |", "|---|---|---|---|---:|---:|"]
    case_lines.extend(
        f"| `{row.setting}` | `{row.case_id}` | {row.threat_model_id or 'not declared'} | {row.regime or 'default'} | {row.method_count} | {row.completed_method_count} |"
        for row in cases
    )
    case_md.write_text("\n".join(case_lines) + "\n", encoding="utf-8")
    frontier_md = destination / "privacy_security_frontier.md"
    frontier_lines = ["# Constraint-aware Privacy/Security Frontiers", "", "Frontiers are computed within one threat-model panel only. Missing axes and hard-constraint failures are ineligible; no cross-panel composite is formed.", "", "| panel | method | eligible | frontier | coverage | constraints | axes | dominated by |", "|---|---|---:|---:|---:|---|---|---|"]
    frontier_lines.extend(
        f"| `{row.panel_id}` | `{row.method_id}` | {'yes' if row.eligible else 'no'} | {'yes' if row.on_frontier else 'no'} | {row.coverage_ratio:.1%} | {row.constraint_status} | `{row.axis_values_json}` | {row.dominated_by or '—'} |"
        for row in frontiers
    )
    frontier_md.write_text("\n".join(frontier_lines) + "\n", encoding="utf-8")
    return case_csv, case_md, frontier_csv, frontier_md


__all__ = [
    "PrivacySecurityCaseRow",
    "PrivacySecurityFrontierRow",
    "build_privacy_security_case_matrix",
    "build_privacy_security_frontiers",
    "write_privacy_security_frontier_artifacts",
]
