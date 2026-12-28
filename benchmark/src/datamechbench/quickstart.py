"""Offline installed-package demonstration with real ML fits and outcome replay."""

from __future__ import annotations

import json
from pathlib import Path

from .market_decisions import execute_study, verify_study
from .report import load_jsonl_results
from .reproduction import scientific_result_digest
from .task_games import load_task, train_game


def quickstart(output: Path, verify=False):
    if verify:
        result = verify_study(output)
        saved = json.loads((output / "quickstart_summary.json").read_text())
        observed = scientific_result_digest(load_jsonl_results(output / "raw_results.jsonl"))
        if observed != saved["scientific_digest"]:
            result["valid"] = False
            result.setdefault("errors", []).append("quickstart_scientific_digest")
        return result
    if output.exists() and any(output.iterdir()):
        raise ValueError("choose an empty output directory")
    dataset, task, _ = load_task("breast_cancer", 101, 120, output)
    games = {}
    records = []
    for model in ["linear", "forest"]:
        game, record = train_game(dataset, task, model, "iid", 4, 8)
        games[game.dataset_id] = game
        records.append(record)
    profiles = {
        "cohorts": [
            dict(
                cohort_id="controlled-posted-offers",
                platform="controlled",
                price_mode="one-off",
                source_row_count=4,
                reported_costs={"o0": ".2", "o1": ".3", "o2": ".4", "o3": ".5"},
            )
        ]
    }
    protocol = dict(
        study_id="installed-package-quickstart-v1",
        price_evidence_semantics="specified_offers",
        budget_ratios=[0.4, 0.8],
        cost_utility_alignments=["permuted"],
        permutation_seed=61224,
        seeds=[7, 11],
        oracle="budget_optimum",
        practical_tie_tolerance=0.01,
        methods=[
            "generalized_proportional_share",
            "cgl_deterministic",
            "cgl_randomized",
            "jt_greedy_tm",
            "jt_random_eom",
            "jt_deterministic_eom",
            "bfm_vm",
            "triple_eagle_randomized",
            "triple_eagle_deterministic",
        ],
        scope="Bundled public ML data with specified offers; installation and replay demonstration, not real transactions or full historical reproduction.",
    )
    result = execute_study(games, profiles, protocol, output)
    raw = load_jsonl_results(output / "raw_results.jsonl")
    summary = dict(
        case_count=result["case_count"],
        run_count=len(raw),
        failed_runs=result["failed_runs"],
        owner_games=len(games),
        model_fits=sum(r["model_fits"] for r in records),
        cold_model_seconds=sum(r["cold_build_seconds"] for r in records),
        scientific_digest=scientific_result_digest(raw),
        scope=protocol["scope"],
    )
    (output / "quickstart_summary.json").write_text(
        json.dumps(summary, sort_keys=True, indent=2) + "\n"
    )
    checked = verify_study(output)
    if not checked["valid"]:
        raise ValueError(checked)
    return summary
