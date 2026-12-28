"""Locally frozen fresh-task confirmation with task-family statistical units."""

from __future__ import annotations

import hashlib
import itertools
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import yaml

from .heldout_sources import build_owner_dataset_from_arff
from .license_market import run_license_study
from .market_decisions import analyze_decisions, case_method_rows, execute_study, make_cases
from .report import load_jsonl_results
from .resource_artifacts import seal_artifacts
from .task_games import train_game


def exact_sign_flip(values):
    values = np.asarray(values, dtype=float)
    if values.size == 0 or not np.isfinite(values).all():
        raise ValueError("finite nonempty differences required")
    observed = abs(float(values.mean()))
    return sum(
        abs(float(np.mean(values * np.asarray(signs)))) >= observed - 1e-12
        for signs in itertools.product([-1, 1], repeat=len(values))
    ) / (2 ** len(values))


def confirm_differences(differences, tests, expected_families=None):
    rows = []
    for spec in tests:
        by_family = differences[spec["id"]]
        values = np.array(list(by_family.values()), dtype=float)
        missing = sorted(set(expected_families or by_family) - set(by_family))
        if missing or not len(values):
            rows.append(
                dict(
                    contrast_id=spec["id"],
                    family_differences=by_family,
                    family_count=len(values),
                    missing_families=missing,
                    testable=False,
                    mean_difference=None,
                    confidence_interval=None,
                    raw_p=None,
                    practical_margin=spec["practical_margin"],
                    exploratory_available_family_mean=float(values.mean()) if len(values) else None,
                    reason="Undefined gain ratios on zero-oracle-gain families; no zero imputation or post-hoc unit deletion.",
                )
            )
            continue
        rng = np.random.default_rng(99173)
        bootstrap = values[rng.integers(0, len(values), size=(10000, len(values)))].mean(axis=1)
        interval = np.quantile(bootstrap, [0.025, 0.975]).tolist()
        rows.append(
            dict(
                contrast_id=spec["id"],
                family_differences=by_family,
                family_count=len(values),
                mean_difference=float(values.mean()),
                confidence_interval=interval,
                raw_p=exact_sign_flip(values),
                practical_margin=spec["practical_margin"],
                testable=True,
                missing_families=[],
            )
        )
    running = 0.0
    for rank, index in enumerate(
        sorted(
            range(len(rows)),
            key=lambda i: rows[i]["raw_p"] if rows[i]["raw_p"] is not None else 1.0,
        )
    ):
        p = rows[index]["raw_p"] if rows[index]["raw_p"] is not None else 1.0
        running = max(running, min(1.0, (len(rows) - rank) * p))
        rows[index]["holm_adjusted_p"] = running if rows[index]["testable"] else None
    for row in rows:
        row["decision"] = (
            (
                "confirmed"
                if row["confidence_interval"][0] > row["practical_margin"]
                and row["holm_adjusted_p"] < 0.05
                else "not_confirmed"
            )
            if row["testable"]
            else "not_testable"
        )
    return rows


def analyze_fresh(output: Path):
    protocol = json.loads((output / "protocol.json").read_text())
    records = json.loads((output / "task_inventory.json").read_text())
    source_by_game = {r["game_id"]: r["dataset_family"] for r in records}
    from .market_decisions import FrozenOwnerGame

    games = {
        k: FrozenOwnerGame(
            v["dataset_id"], tuple(v["owner_ids"]), v["utility_table"], v["test_table"]
        )
        for k, v in json.loads((output / "games.json").read_text()).items()
    }
    profiles = json.loads((output / "price_profiles.json").read_text())
    cases = make_cases(games, profiles, protocol)
    raw = load_jsonl_results(output / "raw_results.jsonl")
    rows = case_method_rows(raw, cases, games, protocol)
    for r in rows:
        r["platform"] = source_by_game[r["dataset_id"]]
    transfer = analyze_decisions(rows, tolerance=protocol["practical_tie_tolerance"])
    counts = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for r in transfer["platform_transfers"]:
        counts[r["platform"]][r["policy"]][0] += r["ineligible_cases"]
        counts[r["platform"]][r["policy"]][1] += r["target_cases"]
    screen = {
        family: (
            v["performance_only"][0] / v["performance_only"][1]
            - v["constraint_qualified"][0] / v["constraint_qualified"][1]
        )
        for family, v in sorted(counts.items())
    }
    licensing = list(map(json.loads, (output / "licensing/outcomes.jsonl").open()))
    by_case = defaultdict(dict)
    for r in licensing:
        by_case[r["case_id"]][r["method_id"]] = r
    paired = defaultdict(list)
    test_paired = defaultdict(list)
    model_by_family = defaultdict(dict)
    for r in records:
        model_by_family[r["dataset_family"]][r["model"]] = games[r["game_id"]]
    for choices in by_case.values():
        a = choices["rights_aware_greedy"]
        b = choices["single_use"]
        if (
            a["exclusive"]
            or not a["valid"]
            or not b["valid"]
            or a["utility_ratio"] is None
            or b["utility_ratio"] is None
        ):
            continue
        family = a["dataset_family"]
        paired[family].append(a["utility_ratio"] - b["utility_ratio"])
        model_games = [model_by_family[family][m] for m in ["linear", "forest"]]
        test_paired[family].append(
            sum(
                g.utility_for_owners(a["allocation"][i], use_test=True)
                - g.utility_for_owners(b["allocation"][i], use_test=True)
                for i, g in enumerate(model_games)
            )
            / 2
        )
    differences = {
        "training_constraint_screening": screen,
        "reusable_license_allocation": {k: float(np.mean(v)) for k, v in sorted(paired.items())},
    }
    wanted = set(source_by_game.values())
    contrasts = confirm_differences(differences, protocol["tests"], wanted)
    result = dict(
        source_count=len(wanted),
        owner_game_count=len(games),
        run_count=len(raw),
        contrasts=contrasts,
        confirmed_count=sum(r["decision"] == "confirmed" for r in contrasts),
        testable_contrast_count=sum(r["testable"] for r in contrasts),
        secondary_test_accuracy_change_by_family={
            k: float(np.mean(v)) for k, v in sorted(test_paired.items())
        },
        secondary_test_scope="Descriptive held-out accuracy change per buyer on the same valid nonexclusive positive-validation-oracle support; outside the two primary hypotheses.",
        registration_scope=protocol["analysis"]["registration"],
        inference_scope=protocol["analysis"]["scope"],
        bootstrap_samples=10000,
        bootstrap_seed=99173,
        multiple_testing="Holm over the two frozen contrasts",
    )
    return result


def run_fresh(root: Path, output: Path):
    config = root / "benchmark/configs/fresh_task_confirmation.yaml"
    freeze = root / "benchmark/evidence/fresh_task_confirmation_freeze.json"
    frozen = json.loads(freeze.read_text())
    if hashlib.sha256(config.read_bytes()).hexdigest() != frozen["protocol_sha256"]:
        raise ValueError("protocol changed after freeze")
    if output.exists() and any(output.iterdir()):
        raise ValueError("output must be empty")
    protocol = yaml.safe_load(config.read_text())
    protocol["started_at_utc"] = datetime.now(timezone.utc).isoformat()
    sources = root / "benchmark/data/fresh_confirmation"
    receipt = json.loads((sources / "source_receipt.json").read_text())
    if {r["openml_id"] for r in receipt["sources"]} != set(protocol["source_ids"]):
        raise ValueError("source inventory mismatch")
    games = {}
    records = []
    for source in receipt["sources"]:
        path = sources / f"{source['openml_id']}.arff"
        if hashlib.sha256(path.read_bytes()).hexdigest() != source["sha256"]:
            raise ValueError("source hash mismatch")
        family = f"openml-{source['openml_id']}-{source['name']}"
        dataset = build_owner_dataset_from_arff(
            path,
            dataset_id=family,
            target_attribute=source["target"],
            seed=protocol["split_seed"],
            maximum_rows=protocol["maximum_rows"],
        )
        for model in protocol["models"]:
            game, record = train_game(
                dataset,
                "classification",
                model,
                protocol["owner_partition"],
                protocol["owner_count"],
                protocol["forest_trees"],
            )
            record["raw_source_sha256"] = source["sha256"]
            games[game.dataset_id] = game
            records.append(record)
    original = json.loads(
        (root / "benchmark/data/market_calibration/dadada_price_profiles.json").read_text()
    )
    profiles = {
        **original,
        "cohorts": [
            dict(c) for c in original["cohorts"] if c["cohort_id"] in protocol["price_cohorts"]
        ],
    }
    for cohort in profiles["cohorts"]:
        values = np.quantile(
            sorted(map(float, cohort["reported_costs"].values())),
            (np.arange(protocol["owner_count"]) + 0.5) / protocol["owner_count"],
        )
        cohort["reported_costs"] = {f"o{i}": str(v) for i, v in enumerate(values)}
    execute_study(games, profiles, protocol, output)
    (output / "task_inventory.json").write_text(
        json.dumps(records, sort_keys=True, indent=2) + "\n"
    )
    (output / "source_receipt.json").write_text(
        json.dumps(receipt, sort_keys=True, indent=2) + "\n"
    )
    (output / "freeze_record.json").write_text(freeze.read_text())
    (output / "frozen_protocol.yaml").write_bytes(config.read_bytes())
    run_license_study(games, records, profiles, protocol, output / "licensing")
    return finalize_fresh(output, root)


def finalize_fresh(output: Path, root: Path):
    config = root / "benchmark/configs/fresh_task_confirmation.yaml"
    findings = analyze_fresh(output)
    (output / "confirmatory_findings.json").write_text(
        json.dumps(findings, sort_keys=True, indent=2) + "\n"
    )
    (output / "analysis_completion_record.json").write_text(
        json.dumps(
            dict(
                completed_at_utc=datetime.now(timezone.utc).isoformat(),
                note="Analysis explicitly abstains on undefined family-level estimands; frozen source IDs, contrasts and raw executions are unchanged.",
            ),
            indent=2,
        )
        + "\n"
    )
    seal_artifacts(
        output,
        [
            Path(__file__),
            config,
            root / "benchmark/src/datamechbench/task_games.py",
            root / "benchmark/src/datamechbench/license_market.py",
            root / "benchmark/src/datamechbench/market_decisions.py",
        ],
    )
    return findings
