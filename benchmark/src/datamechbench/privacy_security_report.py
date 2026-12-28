"""Literature-qualified privacy-first and security-first mechanism boards."""

from __future__ import annotations

import csv
import math
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Iterable, Mapping

import numpy as np

from .metrics import MetricValue
from .models import BenchmarkResult
from .privacy_security_catalog import (
    DEFAULT_CATALOG,
    PrivacySecurityCatalog,
    PrivacySecurityEntry,
    PrivacySecurityPanel,
    load_privacy_security_catalog,
)


@dataclass(frozen=True)
class PrivacySecurityRow:
    board: str
    panel_id: str
    track: str
    setting: str
    method_id: str
    display_name: str
    role: str
    catalog_status: str
    metric_id: str
    direction: str
    mean: float | None
    std: float | None
    case_count: int
    eligible_case_count: int
    observation_count: int
    coverage_ratio: float
    panel_status: str
    rank: int | None
    audit_status: str
    na_reasons: str
    primary_claim: str
    threat_model: str
    protected_object: str
    reference_keys: str
    implementation_fidelity: str
    privacy_epsilon: float | None
    privacy_delta: float | None
    interpretation: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _metric_parts(result: BenchmarkResult, metric_id: str) -> tuple[float | None, str]:
    if result.status != "completed":
        return None, result.error or result.status
    metric = result.metrics.get(metric_id)
    if isinstance(metric, MetricValue):
        if not metric.applicable:
            return None, metric.reason or "not_applicable"
        value = metric.value
    else:
        value = metric
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None, "metric_not_numeric"
    if not math.isfinite(number):
        return None, "metric_not_finite"
    return number, ""


def _entry_row(
    results: tuple[BenchmarkResult, ...],
    panel: PrivacySecurityPanel,
    entry: PrivacySecurityEntry,
    expected_case_ids: frozenset[str],
    expected_cells: frozenset[tuple[str, int]],
) -> PrivacySecurityRow | None:
    selected = [
        result
        for result in results
        if result.track == panel.track
        and result.method_id == entry.method_id
        and result.metadata.get("benchmark_setting") == panel.setting
    ]
    if not selected:
        return None
    by_case: dict[str, list[float]] = {}
    valid_cells: set[tuple[str, int]] = set()
    reasons: set[str] = set()
    observations = 0
    for result in selected:
        cell = (result.case_id, int(result.seed))
        if cell not in expected_cells:
            continue
        value, reason = _metric_parts(result, panel.metric_id)
        if value is None:
            reasons.add(reason)
            continue
        by_case.setdefault(result.case_id, []).append(value)
        valid_cells.add(cell)
        observations += 1
    eligible_cases = len(expected_case_ids)
    missing_cells = expected_cells - valid_cells
    if missing_cells:
        reasons.add(
            "missing_metric_or_result:"
            + ",".join(f"{case}@{seed}" for case, seed in sorted(missing_cells))
        )
    case_values = [
        float(np.mean(by_case[case_id]))
        for case_id in sorted(expected_case_ids)
        if case_id in by_case
    ]
    coverage = len(valid_cells) / len(expected_cells) if expected_cells else 0.0
    mean = float(np.mean(case_values)) if case_values else None
    std = float(np.std(case_values, ddof=1)) if len(case_values) > 1 else (0.0 if case_values else None)
    epsilon_values = {
        float(result.metadata["privacy_epsilon"])
        for result in selected
        if result.metadata.get("privacy_epsilon") is not None
    }
    delta_values = {
        float(result.metadata["privacy_delta"])
        for result in selected
        if result.metadata.get("privacy_delta") is not None
    }
    if entry.status == "executable_algorithmic_core":
        audit_status = "algorithmic_core_only"
    elif entry.role == "comparator":
        audit_status = "comparator_only"
    elif not case_values:
        audit_status = "not_auditable"
    elif coverage < 1.0:
        audit_status = "partially_audited"
    else:
        audit_status = "audited"
    return PrivacySecurityRow(
        board=panel.board,
        panel_id=panel.panel_id,
        track=panel.track,
        setting=panel.setting,
        method_id=entry.method_id,
        display_name=entry.display_name,
        role=entry.role,
        catalog_status=entry.status,
        metric_id=panel.metric_id,
        direction=panel.direction,
        mean=mean,
        std=std,
        case_count=len(case_values),
        eligible_case_count=eligible_cases,
        observation_count=observations,
        coverage_ratio=coverage,
        panel_status="pending_density_check",
        rank=None,
        audit_status=audit_status,
        na_reasons=";".join(sorted(reason for reason in reasons if reason)),
        primary_claim=entry.primary_claim,
        threat_model=entry.threat_model,
        protected_object=entry.protected_object,
        reference_keys=";".join(entry.reference_keys),
        implementation_fidelity=entry.implementation_fidelity,
        privacy_epsilon=(next(iter(epsilon_values)) if len(epsilon_values) == 1 else None),
        privacy_delta=(next(iter(delta_values)) if len(delta_values) == 1 else None),
        interpretation=panel.interpretation,
    )


def _rank_panel(
    rows: list[PrivacySecurityRow], panel: PrivacySecurityPanel
) -> list[PrivacySecurityRow]:
    rankable = [
        row
        for row in rows
        if row.role == "primary_method"
        and row.catalog_status == "executable_primary"
        and row.mean is not None
        and row.coverage_ratio == 1.0
    ]
    if len(rankable) < panel.minimum_ranked_methods:
        return [
            replace(
                row,
                rank=None,
                panel_status="evidence_only_sparse_panel",
                audit_status=(
                    "evidence_only_sparse_panel"
                    if row.role == "primary_method"
                    and row.catalog_status == "executable_primary"
                    else row.audit_status
                ),
            )
            for row in rows
        ]
    ordered = sorted(
        rankable,
        key=lambda row: (
            -float(row.mean) if panel.direction == "maximize" else float(row.mean),
            row.method_id,
        ),
    )
    ranks: dict[str, int] = {}
    previous: float | None = None
    previous_rank = 0
    for position, row in enumerate(ordered, start=1):
        rounded = round(float(row.mean), 12)
        if previous is None or rounded != previous:
            previous = rounded
            previous_rank = position
        ranks[row.method_id] = previous_rank
    return [
        replace(row, rank=ranks.get(row.method_id), panel_status="comparative")
        for row in rows
    ]


def build_privacy_security_rows(
    results: Iterable[BenchmarkResult],
    catalog: PrivacySecurityCatalog | None = None,
    expected_cases: Mapping[tuple[str, str], frozenset[str]] | None = None,
    expected_cells: Mapping[
        tuple[str, ...], frozenset[tuple[str, int]]
    ] | None = None,
) -> tuple[PrivacySecurityRow, ...]:
    """Build only literature-admitted method rows.

    General benchmark methods are absent unless the admission catalog explicitly
    labels them as a comparator. Comparators never receive a primary-board rank.
    """

    catalog = catalog or load_privacy_security_catalog()
    materialized = tuple(results)
    rows: list[PrivacySecurityRow] = []
    for panel in catalog.panels.values():
        panel_expected = (
            expected_cases.get((panel.track, panel.setting), frozenset())
            if expected_cases is not None
            else frozenset(
                result.case_id
                for result in materialized
                if result.track == panel.track
                and result.metadata.get("benchmark_setting") == panel.setting
            )
        )
        panel_rows = []
        for entry in catalog.entries:
            if (
                entry.panel_id != panel.panel_id
                or entry.status == "catalogued_requires_setting"
            ):
                continue
            if expected_cells is not None:
                entry_cells = expected_cells.get(
                    (panel.track, panel.setting, entry.method_id),
                    expected_cells.get((panel.track, panel.setting), frozenset()),
                )
            else:
                observed_seeds = {
                    int(result.seed)
                    for result in materialized
                    if result.track == panel.track
                    and result.method_id == entry.method_id
                    and result.metadata.get("benchmark_setting") == panel.setting
                } or {0}
                entry_cells = frozenset(
                    (case_id, seed)
                    for case_id in panel_expected
                    for seed in observed_seeds
                )
            if panel_expected and not entry_cells:
                entry_cells = frozenset((case_id, 0) for case_id in panel_expected)
            row = _entry_row(
                materialized, panel, entry, panel_expected, entry_cells
            )
            if row is not None:
                panel_rows.append(row)
        rows.extend(_rank_panel(panel_rows, panel))
    return tuple(rows)


def _format(value: float | None) -> str:
    return "N/A" if value is None else f"{value:.6f}"


def _coverage_lines(catalog: PrivacySecurityCatalog, board: str) -> list[str]:
    lines = [
        "| panel | method | role | status | reference | required implementation/setting |",
        "|---|---|---|---|---|---|",
    ]
    for entry in catalog.entries:
        if entry.board != board:
            continue
        lines.append(
            f"| `{entry.panel_id}` | {entry.display_name} (`{entry.method_id}`) | "
            f"{entry.role} | {entry.status} | `{'; '.join(entry.reference_keys)}` | "
            f"{entry.required_work} |"
        )
    return lines


def write_privacy_security_report(
    results: Iterable[BenchmarkResult],
    output_dir: str | Path,
    catalog_path: str | Path = DEFAULT_CATALOG,
    expected_cases: Mapping[tuple[str, str], frozenset[str]] | None = None,
    expected_cells: Mapping[
        tuple[str, ...], frozenset[tuple[str, int]]
    ] | None = None,
) -> tuple[Path, Path]:
    """Write admitted primary rows plus an explicit research coverage table."""

    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    catalog = load_privacy_security_catalog(catalog_path)
    rows = build_privacy_security_rows(
        results, catalog, expected_cases, expected_cells
    )
    csv_path = destination / "privacy_security_leaderboard.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=tuple(PrivacySecurityRow.__dataclass_fields__))
        writer.writeheader()
        writer.writerows(row.to_dict() for row in rows)

    coverage_path = destination / "privacy_security_panel_coverage.csv"
    with coverage_path.open("w", encoding="utf-8", newline="") as stream:
        fields = (
            "panel_id", "board", "execution_status", "minimum_ranked_methods",
            "configured_executable_primary", "observed_rankable", "panel_status",
        )
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for panel in catalog.panels.values():
            configured = sum(
                entry.panel_id == panel.panel_id
                and entry.role == "primary_method"
                and entry.status == "executable_primary"
                for entry in catalog.entries
            )
            panel_rows = [row for row in rows if row.panel_id == panel.panel_id]
            observed = sum(row.rank is not None for row in panel_rows)
            if panel.execution_status != "executable":
                status = "requires_setting"
            elif configured < panel.minimum_ranked_methods:
                status = "evidence_only_catalog_density"
            elif observed < panel.minimum_ranked_methods:
                status = "evidence_only_observed_density"
            else:
                status = "comparative"
            writer.writerow(
                {
                    "panel_id": panel.panel_id,
                    "board": panel.board,
                    "execution_status": panel.execution_status,
                    "minimum_ranked_methods": panel.minimum_ranked_methods,
                    "configured_executable_primary": configured,
                    "observed_rankable": observed,
                    "panel_status": status,
                }
            )

    markdown_path = destination / "privacy_security_leaderboard.md"
    lines = [
        "# Privacy-First and Security-First Mechanism Leaderboards",
        "",
        "These two boards are restricted to data valuation/pricing mechanisms whose cited "
        "research contribution is privacy or security. General-mechanism diagnostics are not "
        "primary-board methods. An ordinary method appears only when the catalog names it as "
        "a comparator, and comparator rows never receive a primary rank.",
        "A panel is ranked only when at least two complete primary mechanisms have full "
        "case coverage. Single-method panels are evidence-only and cannot produce a rank "
        "or Pareto-frontier claim.",
        "",
        "Formal privacy guarantees, empirical disclosure tests, noisy-utility robustness, and "
        "attack robustness are reported as different claims. Missing paper-aligned settings stay "
        "in the coverage table rather than becoming favorable zeroes. There is no cross-board composite score.",
        "",
    ]
    for board in ("privacy", "security"):
        lines.extend([f"## {board.title()}-first mechanisms", ""])
        for panel in catalog.panels.values():
            if panel.board != board or panel.execution_status != "executable":
                continue
            panel_rows = [row for row in rows if row.panel_id == panel.panel_id]
            lines.extend(
                [
                    f"### {panel.panel_id}",
                    "",
                    panel.interpretation,
                    "",
                    "| rank | method | role | privacy budget | metric | mean ± case SD | coverage | status | source claim / threat model |",
                    "|---:|---|---|---|---|---:|---:|---|---|",
                ]
            )
            for row in sorted(panel_rows, key=lambda item: (item.rank is None, item.rank or math.inf, item.method_id)):
                lines.append(
                    f"| {row.rank or '—'} | {row.display_name} (`{row.method_id}`) | {row.role} | "
                    f"{f'ε={row.privacy_epsilon:.4g}, δ={row.privacy_delta:.2g}' if row.privacy_epsilon is not None and row.privacy_delta is not None else 'none / N/A'} | "
                    f"`{row.metric_id}` | {_format(row.mean)} ± {_format(row.std)} | {row.coverage_ratio:.1%} | "
                    f"{row.audit_status} | {row.primary_claim} Threat model: {row.threat_model} |"
                )
            if not panel_rows:
                lines.append("| — | _no compatible run evidence_ | — | — | — | N/A | 0.0% | not_auditable | — |")
            lines.append("")
        lines.extend([f"### {board.title()} research coverage", "", *_coverage_lines(catalog, board), ""])
    markdown_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return csv_path, markdown_path


__all__ = ["PrivacySecurityRow", "build_privacy_security_rows", "write_privacy_security_report"]
