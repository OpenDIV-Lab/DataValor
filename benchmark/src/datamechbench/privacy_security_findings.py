"""Registered, effect-sized findings for the privacy/security evidence suite."""

from __future__ import annotations

import csv
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

import numpy as np

from .metrics import MetricValue
from .models import BenchmarkResult
from .privacy_security_catalog import load_privacy_security_catalog


@dataclass(frozen=True)
class PrivacySecurityFinding:
    finding_id: str
    panel_id: str
    question: str
    status: str
    effect_size: float | None
    effect_unit: str
    case_count: int
    evidence_scope: str
    interpretation: str


def _metric(result: BenchmarkResult, metric_id: str) -> float | None:
    metric = result.metrics.get(metric_id)
    if isinstance(metric, MetricValue):
        if not metric.applicable:
            return None
        metric = metric.value
    try:
        value = float(metric)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _paired_effect(
    results: tuple[BenchmarkResult, ...],
    left_methods: set[str],
    right_methods: set[str],
    metric_id: str,
) -> tuple[float | None, int]:
    def means(methods: set[str]) -> dict[tuple[str, str], float]:
        grouped: dict[tuple[str, str], list[float]] = {}
        for result in results:
            value = _metric(result, metric_id)
            if result.method_id in methods and value is not None:
                grouped.setdefault(
                    (result.case_id, result.method_id.removeprefix("risk_")), []
                ).append(value)
        return {key: float(np.mean(values)) for key, values in grouped.items()}

    left = means(left_methods)
    right = means(right_methods)
    keys = sorted(set(left) & set(right))
    effects = [left[key] - right[key] for key in keys]
    return (float(np.mean(effects)) if effects else None, len(effects))


def _case_paired_effect(
    results: tuple[BenchmarkResult, ...],
    left_method: str,
    right_method: str,
    metric_id: str,
) -> tuple[float | None, int]:
    def means(method_id: str) -> dict[str, float]:
        grouped: dict[str, list[float]] = {}
        for result in results:
            value = _metric(result, metric_id)
            if result.method_id == method_id and value is not None:
                grouped.setdefault(result.case_id, []).append(value)
        return {key: float(np.mean(values)) for key, values in grouped.items()}

    left = means(left_method)
    right = means(right_method)
    keys = sorted(set(left) & set(right))
    effects = [left[key] - right[key] for key in keys]
    return (float(np.mean(effects)) if effects else None, len(effects))


def build_privacy_security_findings(
    results: Iterable[BenchmarkResult],
) -> tuple[PrivacySecurityFinding, ...]:
    materialized = tuple(results)
    deletion_effect, deletion_n = _paired_effect(
        materialized,
        {"risk_derdava_shapley", "risk_derdava_banzhaf", "risk_derdava_beta"},
        {"derdava_shapley", "derdava_banzhaf", "derdava_beta"},
        "post_deletion_tail_utility_ratio",
    )
    findings = [
        PrivacySecurityFinding(
            finding_id="deletion-tail-risk",
            panel_id="SV-DELETION",
            question="Does risk-aware DeRDaVa improve downstream lower-tail utility relative to the same base semivalue?",
            status="observed" if deletion_n >= 2 else "insufficient_evidence",
            effect_size=deletion_effect,
            effect_unit="mean paired increase in tail-utility ratio",
            case_count=deletion_n,
            evidence_scope="paired case and base-semivalue contrasts; descriptive",
            interpretation=(
                "Positive values favor Risk-DeRDaVa; the contrast uses full coalition utility and pairs the same case and base semivalue."
            ),
        )
    ]

    catalog = load_privacy_security_catalog()
    budget_methods = {
        entry.method_id
        for entry in catalog.entries
        if entry.panel_id == "PV-PRIVATE-PROCUREMENT"
        and entry.status in {"executable_primary", "executable_algorithmic_core"}
    }
    correlation_groups: dict[tuple[str, str, str], list[float]] = {}
    for result in materialized:
        if (
            result.metadata.get("benchmark_setting") != "P-PRIVACY-BUDGET"
            or result.method_id not in budget_methods
        ):
            continue
        error = _metric(result, "private_query_absolute_error")
        regime = str(result.metadata.get("cost_data_correlation", ""))
        block = str(result.metadata.get("independent_block", ""))
        if error is not None and regime in {"positive", "negative", "independent"}:
            correlation_groups.setdefault((result.method_id, block, regime), []).append(error)
    correlation_effects = []
    matched = {(method, block) for method, block, _ in correlation_groups}
    for method, block in sorted(matched):
        positive = correlation_groups.get((method, block, "positive"), ())
        independent = correlation_groups.get((method, block, "independent"), ())
        if positive and independent:
            correlation_effects.append(float(np.mean(positive) - np.mean(independent)))
    findings.append(
        PrivacySecurityFinding(
            finding_id="cost-data-correlation",
            panel_id="PV-PRIVATE-PROCUREMENT",
            question="How much does positive cost–data correlation change private-query error relative to independent costs?",
            status="observed" if len(correlation_effects) >= 4 else "insufficient_evidence",
            effect_size=float(np.mean(correlation_effects)) if correlation_effects else None,
            effect_unit="mean paired absolute-error change",
            case_count=len(correlation_effects),
            evidence_scope="matched method/block contrast with identical bits, cost multiset, and privacy requirements; algorithmic-core rows are exploratory",
            interpretation="Positive values mean positive cost/data association worsens query error after holding the population and cost marginal distribution fixed.",
        )
    )

    dp_effect, dp_n = _case_paired_effect(
        materialized,
        "dp_tnn_shapley",
        "dp_knn_shapley",
        "utility_recovery",
    )
    findings.append(
        PrivacySecurityFinding(
            finding_id="matched-private-valuation",
            panel_id="PV-FIXED-DP",
            question="At matched epsilon/delta, how much does DP-TKNN improve owner-deletion rank recovery over private KNN-Shapley?",
            status="observed" if dp_n >= 3 else "insufficient_evidence",
            effect_size=dp_effect,
            effect_unit="mean paired Spearman-correlation increase",
            case_count=dp_n,
            evidence_scope="paired real datasets at epsilon=3 and delta=1e-5; descriptive",
            interpretation="Positive values favor DP-TKNN at the matched accountant and privacy budget; no claim is made outside this budget.",
        )
    )

    noise_effect, noise_n = _case_paired_effect(
        materialized,
        "weighted_banzhaf",
        "banzhaf_exact",
        "noise_clean_rank_correlation",
    )
    findings.append(
        PrivacySecurityFinding(
            finding_id="weighted-noise-transfer",
            panel_id="SV-UTILITY-NOISE",
            question="Does the selected Weighted-Banzhaf prior improve clean-rank recovery over ordinary Data Banzhaf?",
            status="observed" if noise_n >= 5 else "insufficient_evidence",
            effect_size=noise_effect,
            effect_unit="mean paired Kendall-correlation change",
            case_count=noise_n,
            evidence_scope="paired noise cases at one declared weight; descriptive",
            interpretation="Positive values favor the weighted prior; a negative value rejects universal robustness at the selected weight.",
        )
    )

    replication_effect, replication_n = _case_paired_effect(
        materialized,
        "volume_shapley",
        "robust_volume_shapley",
        "replication_reward_share_gain",
    )
    findings.append(
        PrivacySecurityFinding(
            finding_id="replication-defense-transfer",
            panel_id="SV-REPLICATION",
            question="Does Robust Volume Shapley reduce replication reward gain across real datasets?",
            status="observed" if replication_n >= 3 else "insufficient_evidence",
            effect_size=replication_effect,
            effect_unit="mean paired reduction in replication reward-share gain",
            case_count=replication_n,
            evidence_scope="paired real-dataset replication attacks; descriptive",
            interpretation="Positive values favor the robust volume mechanism; dataset-level signs reveal transfer failures hidden by a mean rank.",
        )
    )
    return tuple(findings)


def write_privacy_security_findings(
    results: Iterable[BenchmarkResult], output_dir: str | Path
) -> tuple[Path, Path]:
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    findings = build_privacy_security_findings(results)
    csv_path = destination / "privacy_security_findings.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=tuple(PrivacySecurityFinding.__dataclass_fields__))
        writer.writeheader()
        writer.writerows(asdict(row) for row in findings)
    markdown_path = destination / "privacy_security_findings.md"
    lines = [
        "# Privacy/Security Evidence Findings",
        "",
        "These are registered panel-local contrasts with explicit evidence scope. Exploratory rows are labelled and are not conclusions inferred from a global rank.",
        "",
    ]
    for finding in findings:
        effect = "N/A" if finding.effect_size is None else f"{finding.effect_size:.6f}"
        lines.extend(
            [
                f"## {finding.finding_id}",
                "",
                finding.question,
                "",
                f"- Status: `{finding.status}`",
                f"- Effect: {effect} ({finding.effect_unit})",
                f"- Evidence: {finding.case_count} contrasts; {finding.evidence_scope}",
                f"- Interpretation: {finding.interpretation}",
                "",
            ]
        )
    markdown_path.write_text("\n".join(lines), encoding="utf-8")
    return csv_path, markdown_path


__all__ = ["PrivacySecurityFinding", "build_privacy_security_findings", "write_privacy_security_findings"]
