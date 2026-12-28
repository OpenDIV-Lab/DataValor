"""Read-only outcome, certificate, source-snapshot and fresh-test replay."""

from __future__ import annotations

import itertools
import json
import math
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression, Ridge

from .resource_artifacts import sha256, verify_inventory


def source_snapshots(output):
    provenance = json.loads((output / "provenance.json").read_text())
    errors = []
    for row in provenance["source_snapshots"]:
        p = Path(row["snapshot"])
        if (
            p.is_absolute()
            or ".." in p.parts
            or not (output / p).is_file()
            or sha256(output / p) != row["sha256"]
        ):
            errors.append(("source_snapshot", str(p)))
        if provenance["source_hashes"].get(row["original_path"]) != row["sha256"]:
            errors.append("source_index_mismatch")
    return errors


def verify_scale(output: Path, resolve_references=True):
    errors = verify_inventory(
        output,
        {
            "outcomes.jsonl",
            "task_inventory.json",
            "cases.json",
            "summary.json",
            "protocol.json",
            "provenance.json",
        },
    )
    if errors:
        return dict(valid=False, errors=errors)
    errors.extend(source_snapshots(output))
    from .outcomes import parse_outcome
    from .runner import build_registry
    from .scale_frontier import CoverageGame, coverage_reference

    protocol = json.loads((output / "protocol.json").read_text())["scale"]
    records = json.loads((output / "task_inventory.json").read_text())
    cases = json.loads((output / "cases.json").read_text())
    rows = list(map(json.loads, (output / "outcomes.jsonl").open()))
    # The full method inventory is frozen by the historical 14-method contract.
    methods = [
        "generalized_proportional_share",
        "cgl_deterministic",
        "cgl_randomized",
        "jt_greedy_tm",
        "jt_random_tm",
        "jt_random_eom",
        "jt_deterministic_eom",
        "bfm_vm",
        "triple_eagle_randomized",
        "triple_eagle_deterministic",
        "proportional_share",
        "procurement_vcg",
        "uniform_posted_offer",
        "reverse_second_price",
    ]
    registry = build_registry()
    case_map = {r["case_id"]: r for r in cases}
    game_map = {}
    cost_map = {}
    rechecked = 0
    wanted = {
        (c["case_id"], m, s)
        for c in cases
        for m in methods
        for s in (
            protocol["seeds"] if registry.create(m).spec.stochastic else protocol["seeds"][:1]
        )
    }
    actual = [(r["case_id"], r["method_id"], r["seed"]) for r in rows]
    if len(actual) != len(wanted) or set(actual) != wanted:
        errors.append("case_method_seed_inventory")
    for record in records:
        key = record["game_id"]
        with np.load(output / "games" / f"{key}.npz", allow_pickle=False) as data:
            game_map[key] = CoverageGame(
                tuple(f"o{i}" for i in range(record["owners"])), data["validation"], data["test"]
            )
            cost_map[key] = data["costs"]
        splits = [set(record[k]) for k in ["train_indices", "validation_indices", "test_indices"]]
        if any(a & b for i, a in enumerate(splits) for b in splits[i + 1 :]):
            errors.append(("split_overlap", key))
        owners = [i for group in record["owner_rows"].values() for i in group]
        if sorted(owners) != list(range(record["actual_train_rows"])):
            errors.append(("owner_partition", key))
    for case in cases:
        g = game_map[case["game_id"]]
        costs = cost_map[case["game_id"]]
        ref = case["reference"]
        ids = ref["selected_indices"]
        feasible = sum(costs[ids]) <= case["budget"] + 1e-7
        observed = g.utility([g.owner_ids[i] for i in ids])
        if (
            not feasible
            or abs(observed - ref["lower_bound"]) > 1e-10
            or not 0 <= ref["lower_bound"] <= ref["upper_bound"] <= 1 + 1e-10
        ):
            errors.append(("reference_incumbent", case["case_id"]))
        if len(g.owner_ids) <= 8:
            exact = max(
                g.utility([g.owner_ids[i] for i in subset])
                for n in range(len(costs) + 1)
                for subset in itertools.combinations(range(len(costs)), n)
                if sum(costs[list(subset)]) <= case["budget"] + 1e-9
            )
            if not ref["lower_bound"] - 1e-10 <= exact <= ref["upper_bound"] + 1e-10:
                errors.append(("exact_reference", case["case_id"]))
        if resolve_references:
            fresh = coverage_reference(
                g.validation, costs, case["budget"], protocol["milp_seconds"]
            )
            rechecked += 1
            if (
                fresh["lower_bound"] > ref["upper_bound"] + 1e-7
                or ref["lower_bound"] > fresh["upper_bound"] + 1e-7
            ):
                errors.append(("reference_intervals_disjoint", case["case_id"]))
    completed = 0
    for row in rows:
        if row["status"] == "size_excluded":
            if (
                row["owners"] <= protocol["exact_method_owner_limit"]
                or row["method_id"] not in protocol["exact_only_methods"]
            ):
                errors.append("unexpected_size_exclusion")
            continue
        if row["status"] == "query_exhausted":
            if row["method_query_calls"] != protocol["query_cap"] + 1:
                errors.append("wrong_cap_exhaustion")
            continue
        if row["status"] != "completed":
            errors.append(("unexpected_failure", row["method_id"]))
            continue
        completed += 1
        case = case_map[row["case_id"]]
        g = game_map[row["game_id"]]
        costs = cost_map[row["game_id"]]
        outcome = parse_outcome("procurement", row["outcome"])
        value = g.utility(outcome.selected_ids)
        payments = sum(float(p.amount) for p in outcome.payments)
        complete = all(any(p.payee_id == o for p in outcome.payments) for o in outcome.selected_ids)
        ir = all(
            sum(float(p.amount) for p in outcome.payments if p.payee_id == o) + 1e-8
            >= costs[g.owner_ids.index(o)]
            for o in outcome.selected_ids
        )
        feasible = payments <= case["budget"] + 1e-8
        qualified = complete and ir and feasible
        ref = case["reference"]
        checks = dict(
            utility=value,
            test_coverage=g.utility(outcome.selected_ids, True),
            payment=payments,
            payment_complete=complete,
            seller_ir=ir,
            budget_feasible=feasible,
            qualified=qualified,
            certified_ratio_lower=value / ref["upper_bound"]
            if qualified and ref["upper_bound"] > 0
            else None,
            certified_ratio_upper=min(1.0, value / ref["lower_bound"])
            if qualified and ref["lower_bound"] > 0
            else None,
        )
        for key, expected in checks.items():
            if row[key] != expected:
                errors.append(("outcome_metric", row["case_id"], row["method_id"], key))
        if row["method_query_calls"] > protocol["query_cap"]:
            errors.append("completed_over_cap")
    return dict(
        valid=not errors,
        errors=errors,
        outcome_count=len(rows),
        completed_outcomes_replayed=completed,
        reference_intervals_rechecked=rechecked,
        scope="No model refits or runtime replay. Stored feasible incumbents are checked; reference intervals are independently re-solved and small cases exhaustively enumerated.",
    )


def verify_acquisition(output: Path, replay_selection=True):
    errors = verify_inventory(
        output,
        {
            "outcomes.jsonl",
            "task_inventory.json",
            "summary.json",
            "protocol.json",
            "provenance.json",
            "external_core_parity.json",
        },
    )
    if errors:
        return dict(valid=False, errors=errors)
    errors.extend(source_snapshots(output))
    from .acquisition_resources import select_policy

    protocol = json.loads((output / "protocol.json").read_text())["daved"]
    records = json.loads((output / "task_inventory.json").read_text())
    rows = list(map(json.loads, (output / "outcomes.jsonl").open()))
    tasks = {}
    task_meta = {r["task_id"]: r for r in records}
    for record in records:
        with np.load(output / "tasks" / f"{record['task_id']}.npz", allow_pickle=False) as data:
            tasks[record["task_id"]] = {k: data[k] for k in data.files}
        sets = [set(record[k]) for k in ["train_indices", "validation_indices", "test_indices"]]
        if any(a & b for i, a in enumerate(sets) for b in sets[i + 1 :]):
            errors.append("data_split_overlap")
    wanted = {
        (r["task_id"], b, i, m)
        for r in records
        for b in protocol["budget_ratios"]
        for i in protocol["iterations"]
        for m in protocol["methods"]
    }
    actual = [(r["task_id"], r["budget_ratio"], r["iterations"], r["method_id"]) for r in rows]
    if len(actual) != len(wanted) or set(actual) != wanted:
        errors.append("task_budget_iteration_method_inventory")
    count = 0
    for row in rows:
        if row["status"] != "completed":
            errors.append(("method_failed", row["task_id"], row["method_id"]))
            continue
        count += 1
        d = tasks[row["task_id"]]
        meta = task_meta[row["task_id"]]
        selected = row["selected_indices"]
        costs = d["costs"]
        if len(set(selected)) != len(selected):
            errors.append("duplicate_selection")
        payment = float(sum(costs[selected]))
        expected_payments = {str(i): float(costs[i]) for i in selected}
        if (
            row["payments"] != expected_payments
            or row["total_payment"] != payment
            or row["budget_feasible"] != (payment <= row["budget"] + 1e-8)
        ):
            errors.append("payment_replay")
        if replay_selection:
            replay = select_policy(
                row["method_id"],
                d["seller"],
                d["buyer"],
                costs,
                row["budget"],
                row["iterations"],
                row["seed"],
            )
            if replay != selected:
                errors.append(("selection_replay", row["task_id"], row["method_id"]))
        if not selected:
            values, counts = np.unique(d["y_train"], return_counts=True)
            center = (
                float(np.mean(d["y_train"]))
                if meta["task"] == "regression"
                else values[np.argmax(counts)]
            )
            prediction = np.full(len(d["test"]), center)
        elif meta["task"] == "classification" and len(np.unique(d["y_train"][selected])) < 2:
            prediction = np.full(len(d["test"]), d["y_train"][selected][0])
        else:
            model = (
                Ridge(alpha=1.0)
                if meta["task"] == "regression"
                else LogisticRegression(max_iter=500, random_state=row["seed"])
            )
            model.fit(d["seller"][selected], d["y_train"][selected])
            prediction = model.predict(d["test"])
        error = (
            float(np.mean((prediction - d["y_test"]) ** 2))
            if meta["task"] == "regression"
            else float(1 - np.mean(prediction == d["y_test"]))
        )
        utility = (
            1 / (1 + error / max(float(np.var(d["y_train"])), 1e-12))
            if meta["task"] == "regression"
            else 1 - error
        )
        if not math.isclose(row["test_utility"], utility, rel_tol=1e-9, abs_tol=1e-12):
            errors.append("heldout_prediction_replay")
    return dict(
        valid=not errors,
        errors=errors,
        outcome_count=len(rows),
        model_predictions_replayed=count,
        selection_replayed=replay_selection,
        scope="Saved train/design/test features, posted payments, optional policy replay and fresh evaluator fits; runtime is not replayed.",
    )


def verify_fresh(output: Path):
    errors = verify_inventory(
        output,
        {
            "confirmatory_findings.json",
            "frozen_protocol.yaml",
            "freeze_record.json",
            "source_receipt.json",
            "raw_results.jsonl",
        },
    )
    if errors:
        return dict(valid=False, errors=errors)
    errors.extend(source_snapshots(output))
    from .fresh_confirmation import analyze_fresh
    from .license_market import replay_license_study
    from .market_decisions import verify_study

    freeze = json.loads((output / "freeze_record.json").read_text())
    if sha256(output / "frozen_protocol.yaml") != freeze["protocol_sha256"]:
        errors.append("changed_frozen_protocol")
    base = verify_study(output)
    if not base["valid"]:
        errors.append(("outcome_replay", base["errors"]))
    license_result = replay_license_study(output / "licensing")
    if not license_result["valid"]:
        errors.append(("license_replay", license_result["errors"]))
    expected = analyze_fresh(output)
    actual = json.loads((output / "confirmatory_findings.json").read_text())
    if expected != actual:
        errors.append("statistical_analysis_replay")
    return dict(
        valid=not errors,
        errors=errors,
        source_count=expected["source_count"],
        run_count=expected["run_count"],
        hypotheses_recomputed=len(expected["contrasts"]),
        scope="Frozen raw-outcome and exact sign-flip/Holm/bootstrap replay; local registration is not external registration.",
    )


def verify_private_count(output: Path):
    errors = verify_inventory(
        output,
        {
            "outcomes.jsonl",
            "cases.json",
            "protocol.json",
            "summary.json",
            "contract_comparison.csv",
            "provenance.json",
        },
    )
    if errors:
        return dict(valid=False, errors=errors)
    errors.extend(source_snapshots(output))
    from decimal import Decimal

    from .models import ProcurementInput
    from .outcomes import parse_outcome
    from .private_count_completion import fixed_posted_count, smq_count
    from .runner import build_registry

    protocol = json.loads((output / "protocol.json").read_text())
    cases = {c["case_id"]: c for c in json.loads((output / "cases.json").read_text())}
    rows = list(map(json.loads, (output / "outcomes.jsonl").open()))
    expected = {
        (c, m, s) for c in cases for m in protocol["methods"] for s in protocol["noise_seeds"]
    }
    keys = [(r["case_id"], r["method_id"], r["seed"]) for r in rows]
    if len(keys) != len(expected) or set(keys) != expected:
        errors.append("count_case_method_seed_inventory")
    fair = build_registry().create("fairquery_fixed_budget")
    for row in rows:
        case = cases[row["case_id"]]
        public = ProcurementInput(
            tuple(case["owners"]),
            {o: Decimal(str(c)) for o, c in case["costs"].items()},
            Decimal(str(case["budget"])),
            lambda ids: float(len(ids)),
            metadata={
                "private_bits": case["bits"],
                "privacy_requirements": {o: 1.0 for o in case["owners"]},
            },
        )
        method = row["method_id"]
        seed = row["seed"]
        reproduced = (
            fair.allocate(public, seed)
            if method == "fairquery_fixed_budget"
            else smq_count(public, seed)
            if method == "single_minded_count_pe"
            else fixed_posted_count(public, seed)
        )
        saved = parse_outcome("procurement", row["outcome"])
        if reproduced.selected_ids != saved.selected_ids or reproduced.payments != saved.payments:
            errors.append(("count_allocation_payment", row["case_id"], method))
        estimate = float(reproduced.diagnostics["private_query_estimate"])
        truth = sum(case["bits"].values())
        paid = sum(float(p.amount) for p in saved.payments)
        epsilon = float(reproduced.diagnostics["privacy_epsilon"])
        expected_payment = reproduced.diagnostics.get("expected_payment")
        ir = all(
            sum(float(p.amount) for p in saved.payments if p.payee_id == o) + 1e-9
            >= case["costs"][o] * epsilon
            for o in saved.selected_ids
        )
        checks = dict(
            estimate=estimate,
            truth=truth,
            total_payment=paid,
            expected_payment=expected_payment,
            absolute_error=abs(estimate - truth),
            squared_error=(estimate - truth) ** 2,
            seller_ir=ir,
            hard_budget_feasible=paid <= case["budget"] + 1e-9,
            privacy_ceiling_met=epsilon <= 1 + 1e-10,
            purchased_privacy=len(saved.selected_ids) * epsilon,
            native_contract_met=(
                expected_payment <= case["budget"] + 1e-9
                if expected_payment is not None
                else paid <= case["budget"] + 1e-9
            ),
        )
        for key, value in checks.items():
            if row[key] != value:
                errors.append(("count_metric", row["case_id"], method, key))
    summary = json.loads((output / "summary.json").read_text())
    checks = {
        "case_count": len(cases),
        "outcome_count": len(rows),
        "native_contract_failures": sum(not r["native_contract_met"] for r in rows),
        "ir_failures": sum(not r["seller_ir"] for r in rows),
        "privacy_ceiling_failures": sum(not r["privacy_ceiling_met"] for r in rows),
        "hard_budget_failures_by_method": {
            m: sum(not r["hard_budget_feasible"] for r in rows if r["method_id"] == m)
            for m in protocol["methods"]
        },
    }
    if any(summary[k] != v for k, v in checks.items()):
        errors.append("count_summary")
    return dict(
        valid=not errors,
        errors=errors,
        outcome_count=len(rows),
        case_count=len(cases),
        scope="Allocation, payments, noisy count, error and native/hard-budget checks replayed from public synthetic cases and saved seeds; not a deployed private-release certification.",
    )


def verify_dam(output: Path):
    errors = verify_inventory(
        output,
        {
            "offers.json",
            "markets.json",
            "price_parity.json",
            "summary.json",
            "source_receipt.json",
            "member_inventory.json",
            "provenance.json",
        },
    )
    if errors:
        return dict(valid=False, errors=errors)
    errors.extend(source_snapshots(output))
    from ._vendor.dam.pricefunction import PriceFunction
    from .dam_bridge import PublicOffer

    offers = {
        (r["market_id"], r["seller_id"]): r
        for r in json.loads((output / "offers.json").read_text())
    }
    rows = json.loads((output / "price_parity.json").read_text())
    keys = []
    for row in rows:
        raw = offers[(row["market_id"], row["seller_id"])]
        offer = PublicOffer(
            str(row["seller_id"]), raw["reported_row_count"], raw["full_posted_quote"]
        )
        author = PriceFunction()
        author.setup(offer.full_price, raw["source_price_mode"], offer.row_count)
        expected = author.get_price_samplesize(row["quantity"])
        actual = offer.quote(row["quantity"])
        if (
            row["adapter_quote"] != actual
            or row["author_quote"] != expected
            or row["absolute_difference"] != abs(actual - expected)
        ):
            errors.append("quote_replay")
        keys.append((row["market_id"], row["seller_id"], row["quantity"]))
    if len(set(keys)) != len(keys):
        errors.append("duplicate_quote")
    wanted = {
        (market, seller, q)
        for (market, seller), r in offers.items()
        for q in {
            0,
            1,
            min(5, r["reported_row_count"]),
            r["reported_row_count"] // 2,
            r["reported_row_count"],
        }
    }
    if set(keys) != wanted:
        errors.append("quote_inventory")
    summary = json.loads((output / "summary.json").read_text())
    if summary["paired_post_purchase_utility_count"] != 0:
        errors.append("unavailable_hidden_data_overclaim")
    return dict(
        valid=not errors,
        errors=errors,
        offer_count=len(offers),
        quote_comparisons_replayed=len(rows),
        scope="Public offer and pricing replay. Preview member hashes remain bound receipts; no hidden seller data or purchase utility is inferred.",
    )
