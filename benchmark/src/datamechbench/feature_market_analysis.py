"""Support-aware family/platform summaries for the feature-visible study."""

from __future__ import annotations

import csv
import itertools
import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import mean

import yaml

from .feature_contract_market import mask_key
from .market_contract import procurement_payment_complete, validate_market_structure
from .models import ProcurementInput
from .outcomes import parse_outcome
from .resource_artifacts import seal_artifacts, verify_inventory
from .runner import build_registry


def load_rows(path):
    return [json.loads(s) for s in path.read_text().splitlines()]


def verify_feature_market(output: Path):
    errors = verify_inventory(
        output,
        {
            "outcomes.jsonl",
            "cases.json",
            "task_inventory.json",
            "summary.json",
            "frozen_protocol.yaml",
            "freeze_record.json",
        },
    )
    protocol = yaml.safe_load((output / "frozen_protocol.yaml").read_text())
    cases = {x["case_id"]: x for x in json.loads((output / "cases.json").read_text())}
    games = {
        g["game_id"]: g
        for p in (output / "games").glob("*.json")
        for g in [json.loads(p.read_text())]
    }
    rows = load_rows(output / "outcomes.jsonl")
    registry = build_registry()
    expected = set()
    status = defaultdict(int)
    for case in cases.values():
        for method in [*protocol["procurement_methods"], *protocol["controls"]]:
            stochastic = (
                registry.create(method).spec.stochastic
                if method in protocol["procurement_methods"]
                else method == "uniform_random"
            )
            for seed in protocol["seeds"] if stochastic else protocol["seeds"][:1]:
                expected.add((case["case_id"], method, seed))
    keys = [(r["case_id"], r["method_id"], r["seed"]) for r in rows]
    if len(keys) != len(expected) or set(keys) != expected:
        errors.append("case_method_seed_inventory")
    import numpy as np

    for game in games.values():
        if "coverage_vectors" in game:
            coverage = np.asarray(game["coverage_vectors"])
            for mask, value in enumerate(game["feature_utility"]):
                selected = [i for i in range(len(coverage)) if mask >> i & 1]
                reference = float(coverage[selected].max(axis=0).mean()) if selected else 0.0
                if abs(reference - value) > 1e-12:
                    errors.append(("coverage", game["game_id"], mask))
    for case in cases.values():
        game = games[case["game_id"]]
        owners = game["owner_ids"]
        costs = {o: Decimal(v) for o, v in case["costs"].items()}
        budget = Decimal(case["budget"])
        values = game["feature_utility"]
        best = max(
            float(v)
            for m, v in enumerate(values)
            if sum((costs[o] for i, o in enumerate(owners) if m >> i & 1), Decimal(0)) <= budget
        )
        if abs(best - case["oracle_utility"]) > 1e-12:
            errors.append(("finite_oracle", case["case_id"]))
    for r in rows:
        status[r["status"]] += 1
        if r["status"] != "completed":
            continue
        case = cases[r["case_id"]]
        game = games[r["game_id"]]
        owners = game["owner_ids"]
        o = parse_outcome("procurement", r["outcome"])
        public = ProcurementInput(
            tuple(owners),
            {k: Decimal(v) for k, v in case["costs"].items()},
            Decimal(case["budget"]),
            lambda ids: game["feature_utility"][mask_key(ids, owners)],
        )
        validate_market_structure(public, o)
        mask = mask_key(o.selected_ids, owners)
        paid = defaultdict(lambda: Decimal(0))
        for p in o.payments:
            paid[p.payee_id] += p.amount
        complete = procurement_payment_complete(o, {"payments"})
        total = sum(paid.values(), Decimal(0))
        ir = complete and all(
            paid[s] + Decimal("1e-9") >= Decimal(case["costs"][s]) for s in o.selected_ids
        )
        hard = total <= Decimal(case["budget"]) + Decimal("1e-9")
        ref = case["oracle_utility"]
        checks = dict(
            payment_complete=complete,
            hard_budget_feasible=hard,
            seller_ir=ir,
            qualified=complete and ir and hard,
            feature_utility=game["feature_utility"][mask],
            oracle_ratio=game["feature_utility"][mask] / ref if ref > 0 else None,
            heldout_utility=game["heldout_utility"][mask],
            heldout_empty_utility=game["heldout_utility"][0],
            heldout_gain=game["heldout_utility"][mask] - game["heldout_utility"][0],
            total_payment=str(total),
        )
        for key, v in checks.items():
            if r[key] != v:
                errors.append(("metric", r["case_id"], r["method_id"], key))
    return dict(
        valid=not errors,
        errors=errors,
        outcome_count=len(rows),
        case_count=len(cases),
        oracle_cases_reenumerated=len(cases),
        status_counts=dict(status),
        scope="Recomputes every recorded allocation/payment/feature/task metric and all exact finite reference values. Original model fits and preprocessing are a separate reconstruction check.",
    )


def case_means(source):
    protocol = yaml.safe_load((source / "frozen_protocol.yaml").read_text())
    games = {
        g["game_id"]: g
        for p in (source / "games").glob("*.json")
        for g in [json.loads(p.read_text())]
    }
    group = defaultdict(list)
    registry = build_registry()
    for r in load_rows(source / "outcomes.jsonl"):
        group[(r["case_id"], r["method_id"])].append(r)
    out = []
    for (case, method), rows in group.items():
        stochastic = (
            registry.create(method).spec.stochastic
            if method in protocol["procurement_methods"]
            else method == "uniform_random"
        )
        expected = set(protocol["seeds"] if stochastic else protocol["seeds"][:1])
        complete = {r["seed"] for r in rows if r["status"] == "completed"} == expected and len(
            rows
        ) == len(expected)
        qualified = complete and all(r["qualified"] for r in rows)
        r = rows[0]
        game = games[r["game_id"]]
        record = {
            k: r[k]
            for k in [
                "case_id",
                "game_id",
                "dataset_family",
                "method_id",
                "role",
                "platform",
                "cohort_id",
                "price_mode",
                "partition",
                "bandwidth_scale",
                "assignment",
                "budget_ratio",
            ]
        }
        record.update(
            complete=complete,
            qualified=qualified,
            seed_count=len(rows),
            source_origin=game["source_origin"],
            task=game["task"],
            heldout_unit=game["heldout_unit"],
        )
        for metric in [
            "oracle_ratio",
            "feature_utility",
            "heldout_utility",
            "heldout_gain",
            "seconds",
            "method_utility_calls",
        ]:
            values = [x.get(metric) for x in rows]
            record[metric] = (
                mean(values) if complete and all(v is not None for v in values) else None
            )
        out.append(record)
    return out


def hierarchical_mean(rows, metric):
    """Equal families, platforms within family, and price modes within platform."""
    by = defaultdict(list)
    for r in rows:
        if r[metric] is not None:
            by[(r["dataset_family"], r["platform"], r["price_mode"])].append(r[metric])
    platform = defaultdict(list)
    for (family, p, mode), v in by.items():
        platform[(family, p)].append(mean(v))
    family = defaultdict(list)
    for (f, p), v in platform.items():
        family[f].append(mean(v))
    return {f: mean(v) for f, v in family.items()}


def build_findings(source: Path, destination: Path):
    destination.mkdir(parents=True, exist_ok=True)
    rows = case_means(source)
    native = sorted({r["method_id"] for r in rows if r["role"] == "method"})
    methods = sorted({r["method_id"] for r in rows})
    families = sorted(
        {r["dataset_family"] for r in rows if r["source_origin"] == "measurement_derived"}
    )
    primary = [r for r in rows if r["source_origin"] == "measurement_derived"]
    cells = {(r["case_id"], r["method_id"]): r for r in rows}
    quality = []
    pairwise = []
    downstream = []
    for width in [0.25, 1.0]:
        for budget in [0.15, 0.35, 0.65]:
            subset = [
                r for r in primary if r["bandwidth_scale"] == width and r["budget_ratio"] == budget
            ]
            for method in methods:
                bank = [r for r in subset if r["method_id"] == method]
                qualified = [r for r in bank if r["qualified"]]
                by = hierarchical_mean(qualified, "oracle_ratio")
                accuracy = hierarchical_mean(
                    [r for r in qualified if r["task"] == "classification"], "heldout_gain"
                )
                regression = hierarchical_mean(
                    [r for r in qualified if r["task"] == "regression"], "heldout_gain"
                )
                quality.append(
                    dict(
                        bandwidth=width,
                        budget_ratio=budget,
                        method_id=method,
                        case_count=len(bank),
                        complete_cases=sum(r["complete"] for r in bank),
                        qualified_cases=len(qualified),
                        qualified_family_count=len(by),
                        family_macro_feature_ratio=mean(by.values()) if by else None,
                        class_family_macro_heldout_gain=mean(accuracy.values())
                        if accuracy
                        else None,
                        reg_family_macro_heldout_gain=mean(regression.values())
                        if regression
                        else None,
                    )
                )
            for left, right in itertools.combinations(native, 2):
                a = {r["case_id"]: r for r in subset if r["method_id"] == left}
                b = {r["case_id"]: r for r in subset if r["method_id"] == right}
                paired = []
                for case in sorted(set(a) & set(b)):
                    if (
                        not (a[case]["qualified"] and b[case]["qualified"])
                        or a[case]["oracle_ratio"] is None
                        or b[case]["oracle_ratio"] is None
                    ):
                        continue
                    r = dict(a[case])
                    r["difference"] = r["oracle_ratio"] - b[case]["oracle_ratio"]
                    paired.append(r)
                by = hierarchical_mean(paired, "difference")
                supported = set(by) == set(families) and set(a) == set(b) and len(paired) == len(a)
                delta = mean(by.values()) if supported else None
                pairwise.append(
                    dict(
                        bandwidth=width,
                        budget_ratio=budget,
                        left=left,
                        right=right,
                        common_case_count=len(paired),
                        family_count=len(by),
                        complete_family_support=supported,
                        mean_difference=delta,
                        **{
                            f"separated_{str(t)}": supported and abs(delta) > t
                            for t in [0.0, 0.01, 0.02, 0.05]
                        },
                    )
                )
            # Freeze selection on other dataset families, using only the design metric and all-case constraints.
            for target in families:
                training = [r for r in subset if r["dataset_family"] != target]
                eligible = []
                for method in native:
                    bank = [r for r in training if r["method_id"] == method]
                    if bank and all(r["qualified"] and r["oracle_ratio"] is not None for r in bank):
                        eligible.append(
                            (mean(hierarchical_mean(bank, "oracle_ratio").values()), method)
                        )
                selected = (
                    sorted(eligible, key=lambda x: (-x[0], x[1]))[0][1]
                    if eligible
                    else "buy_nothing"
                )
                target_rows = [
                    r
                    for r in subset
                    if r["dataset_family"] == target and r["method_id"] == selected
                ]
                for r in target_rows:
                    cheap = cells[(r["case_id"], "cheapest_first")]
                    greedy = cells[(r["case_id"], "density_greedy")]
                    downstream.append(
                        dict(
                            dataset_family=target,
                            case_id=r["case_id"],
                            platform=r["platform"],
                            price_mode=r["price_mode"],
                            bandwidth=width,
                            budget_ratio=budget,
                            selected_method=selected,
                            qualified=r["qualified"],
                            task=r["task"],
                            heldout_unit=r["heldout_unit"],
                            heldout_gain=r["heldout_gain"],
                            gain_over_cheapest=r["heldout_utility"] - cheap["heldout_utility"]
                            if r["qualified"] and cheap["qualified"]
                            else None,
                            gain_over_density=r["heldout_utility"] - greedy["heldout_utility"]
                            if r["qualified"] and greedy["qualified"]
                            else None,
                            feature_ratio=r["oracle_ratio"],
                        )
                    )
    resolution = []
    for width in [0.25, 1.0]:
        for budget in [0.15, 0.35, 0.65]:
            bank = [p for p in pairwise if p["bandwidth"] == width and p["budget_ratio"] == budget]
            resolution.append(
                dict(
                    bandwidth=width,
                    budget_ratio=budget,
                    total_native_pairs=len(bank),
                    full_family_support_pairs=sum(p["complete_family_support"] for p in bank),
                    **{
                        f"separated_{str(t)}": sum(p[f"separated_{str(t)}"] for p in bank)
                        for t in [0.0, 0.01, 0.02, 0.05]
                    },
                )
            )
    per_family = defaultdict(list)
    for r in downstream:
        per_family[r["dataset_family"]].append(r)
    chosen = {
        f: dict(
            heldout_unit=rr[0]["heldout_unit"],
            case_count=len(rr),
            qualified_cases=sum(r["qualified"] for r in rr),
            gain_above_empty=mean(r["heldout_gain"] for r in rr),
            gain_over_cheapest=mean(
                r["gain_over_cheapest"] for r in rr if r["gain_over_cheapest"] is not None
            )
            if any(r["gain_over_cheapest"] is not None for r in rr)
            else None,
            gain_over_density=mean(
                r["gain_over_density"] for r in rr if r["gain_over_density"] is not None
            )
            if any(r["gain_over_density"] is not None for r in rr)
            else None,
        )
        for f, rr in per_family.items()
    }
    # Also retain an explicitly hierarchical summary across platforms/modes.
    for f, rr in per_family.items():
        for metric in ["heldout_gain", "gain_over_cheapest", "gain_over_density"]:
            chosen[f]["hierarchical_" + metric] = hierarchical_mean(rr, metric).get(f)
    for name, bank in [
        ("case_method_means", rows),
        ("quality_frontier", quality),
        ("pairwise_resolution", pairwise),
        ("selection_transfer", downstream),
    ]:
        with (destination / f"{name}.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(bank[0]))
            writer.writeheader()
            writer.writerows(bank)
    summary = dict(
        primary_measurement_families=len(families),
        auxiliary_constructed_families=2,
        native_method_count=len(native),
        control_count=4,
        case_method_cells=len(rows),
        resolution=resolution,
        source_family_transfer=chosen,
        source_qualification_failures={
            m: sum(not r["qualified"] for r in primary if r["method_id"] == m) for m in methods
        },
        aggregation="All-seed completion before qualification; equal dataset families, equal platforms within family, equal modes within platform. Constructed auxiliary sources are retained in raw results but separated from the measurement-derived primary descriptive view.",
        inference="Exploratory practical differences on the declared panel. No significance claim, market-population probability, task deletion, or new confirmatory hypothesis.",
        metric_separation="Feature objective/oracle ratios share a common unit. Downstream accuracy and bounded regression utility remain separate; no monetary conversion or cross-lane scalar.",
    )
    (destination / "summary.json").write_text(json.dumps(summary, sort_keys=True, indent=2) + "\n")
    seal_artifacts(destination, [Path(__file__)])
    return summary
