"""Task-native, support-aware summaries for the external-resource extensions."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from statistics import fmean

import numpy as np

from .extension_analysis import write_csv
from .resource_artifacts import seal_artifacts


def derive_resource_findings(root: Path, output: Path):
    output.mkdir(parents=True, exist_ok=True)
    scale = root / "benchmark/outputs/data_backed_scale_v1"
    raw = list(map(json.loads, (scale / "outcomes.jsonl").open()))
    grouped = defaultdict(list)
    for row in raw:
        grouped[(row["case_id"], row["method_id"])].append(row)
    case_rows = []
    for (_, method), rs in grouped.items():
        complete = all(r["status"] == "completed" for r in rs)
        qualified = complete and all(r["qualified"] for r in rs)
        excluded = all(r["status"] == "size_excluded" for r in rs)
        head = rs[0]
        case_rows.append(
            dict(
                case_id=head["case_id"],
                method_id=method,
                family=head["family"],
                owners=head["owners"],
                requested_rows=head["requested_rows"],
                budget_ratio=head["budget_ratio"],
                complete=complete,
                qualified=qualified,
                size_excluded=excluded,
                seed_count=len(rs),
                mean_ratio_lower=fmean(r["certified_ratio_lower"] for r in rs)
                if qualified and all(r["certified_ratio_lower"] is not None for r in rs)
                else None,
                mean_seconds=fmean(r["seconds"] for r in rs) if complete else None,
                max_queries=max(r["method_query_calls"] for r in rs) if complete else None,
                peak_python_tracked_bytes=max(r["tracemalloc_peak_bytes"] for r in rs)
                if complete
                else None,
            )
        )
    write_csv(output / "scale_case_support.csv", case_rows)
    by_group = defaultdict(list)
    for row in case_rows:
        by_group[(row["owners"], row["budget_ratio"], row["method_id"])].append(row)
    scale_summary = []
    for (n, b, m), rs in sorted(by_group.items()):
        eligible = [r for r in rs if r["qualified"] and r["mean_ratio_lower"] is not None]
        families = defaultdict(list)
        for r in eligible:
            families[r["family"]].append(r)
        scale_summary.append(
            dict(
                owners=n,
                budget_ratio=b,
                method_id=m,
                case_count=len(rs),
                completed_cases=sum(r["complete"] for r in rs),
                qualified_cases=sum(r["qualified"] for r in rs),
                size_excluded_cases=sum(r["size_excluded"] for r in rs),
                qualified_family_count=len(families),
                family_macro_ratio_lower=fmean(
                    fmean(r["mean_ratio_lower"] for r in group) for group in families.values()
                )
                if families
                else None,
                family_macro_seconds=fmean(
                    fmean(r["mean_seconds"] for r in group) for group in families.values()
                )
                if families
                else None,
                maximum_queries=max((r["max_queries"] for r in rs if r["complete"]), default=None),
                maximum_python_tracked_bytes=max(
                    (r["peak_python_tracked_bytes"] for r in rs if r["complete"]), default=None
                ),
            )
        )
    write_csv(output / "scale_frontier.csv", scale_summary)
    acq = root / "benchmark/outputs/source_acquisition_v1"
    acquisition = list(map(json.loads, (acq / "outcomes.jsonl").open()))
    grouped = defaultdict(list)
    lookup = {}
    for r in acquisition:
        lookup[(r["task_id"], r["budget_ratio"], r["iterations"], r["method_id"])] = r
        grouped[(r["family"], r["budget_ratio"], r["iterations"], r["method_id"])].append(r)
    acq_summary = []
    for (family, b, i, m), rs in sorted(grouped.items()):
        completed = [r for r in rs if r["status"] == "completed"]
        valid = [r for r in completed if r["budget_feasible"] and r["posted_price_ir"]]
        acq_summary.append(
            dict(
                family=family,
                budget_ratio=b,
                iterations=i,
                method_id=m,
                split_count=len(rs),
                completed_splits=len(completed),
                qualified_splits=len(valid),
                utility_unit=valid[0]["utility_unit"] if valid else None,
                mean_test_utility=fmean(r["test_utility"] for r in valid) if valid else None,
                mean_selection_seconds=fmean(r["selection_seconds"] for r in valid)
                if valid
                else None,
            )
        )
    write_csv(output / "acquisition_by_family.csv", acq_summary)
    variant_pairs = []
    for key, author in lookup.items():
        if key[-1] != "daved_author" or author["status"] != "completed":
            continue
        other = lookup[(*key[:-1], "daved_refreshed_loss")]
        if other["status"] != "completed":
            continue
        variant_pairs.append(
            dict(
                task_id=author["task_id"],
                family=author["family"],
                budget_ratio=author["budget_ratio"],
                iterations=author["iterations"],
                utility_unit=author["utility_unit"],
                selected_set_changed=set(author["selected_indices"])
                != set(other["selected_indices"]),
                test_utility_change=other["test_utility"] - author["test_utility"],
            )
        )
    write_csv(output / "source_variant_pairs.csv", variant_pairs)
    private = root / "benchmark/outputs/private_count_completion_v1"
    private_rows = list(map(json.loads, (private / "outcomes.jsonl").open()))
    grouped = defaultdict(list)
    cost_cases = defaultdict(dict)
    for r in private_rows:
        grouped[(r["owners"], r["prevalence"], r["budget_fraction"], r["method_id"])].append(r)
        cost_cases[r["method_id"]][r["case_id"]] = r
    private_summary = []
    for (n, p, b, m), rs in sorted(grouped.items()):
        error = [(np.clip(r["estimate"], 0, n) - r["truth"]) ** 2 for r in rs]
        private_summary.append(
            dict(
                owners=n,
                prevalence=p,
                budget_fraction=b,
                method_id=m,
                cost_case_count=len({r["case_id"] for r in rs}),
                noise_draw_count=len(rs),
                native_budget_contract=rs[0]["native_budget_contract"],
                clipped_normalized_rmse=float(np.sqrt(np.mean(error)) / n),
                hard_budget_feasible_fraction=fmean(r["hard_budget_feasible"] for r in rs),
                native_contract_met_fraction=fmean(r["native_contract_met"] for r in rs),
            )
        )
    write_csv(output / "private_count_clipped_frontier.csv", private_summary)
    result = dict(
        scale_game_count=json.loads((scale / "summary.json").read_text())["game_count"],
        scale_reference_count=json.loads((scale / "summary.json").read_text())["reference_count"],
        scale_certified_references=json.loads((scale / "summary.json").read_text())[
            "certified_references"
        ],
        acquisition_source_variant_pairs=len(variant_pairs),
        acquisition_source_variant_selection_changes=sum(
            r["selected_set_changed"] for r in variant_pairs
        ),
        acquisition_variant_changes_by_family={
            family: {
                "pairs": len([r for r in variant_pairs if r["family"] == family]),
                "selection_changes": sum(
                    r["selected_set_changed"] for r in variant_pairs if r["family"] == family
                ),
                "mean_task_utility_change": fmean(
                    r["test_utility_change"] for r in variant_pairs if r["family"] == family
                ),
                "unit": next(r["utility_unit"] for r in variant_pairs if r["family"] == family),
            }
            for family in sorted({r["family"] for r in variant_pairs})
        },
        private_count_cost_cases={m: len(rs) for m, rs in cost_cases.items()},
        private_count_hard_budget_failing_cost_cases={
            m: sum(not r["hard_budget_feasible"] for r in rs.values())
            for m, rs in cost_cases.items()
        },
        aggregation_scope="All-seed completion before scale qualification, dataset-family macro weights for scale, per-family task units for acquisition; private noise draws are nested in cost cases. No cross-task composite.",
        interpretive_scope="Source-code variants and clipped-count postprocessing are descriptive companions, outside the two frozen fresh-task hypotheses.",
    )
    (output / "findings.json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    seal_artifacts(
        output,
        [
            Path(__file__),
            scale / "artifact_manifest.json",
            acq / "artifact_manifest.json",
            private / "artifact_manifest.json",
        ],
    )
    return result
