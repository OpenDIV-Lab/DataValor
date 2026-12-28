"""Build an exact list of score requests using offers only, then optionally score it."""

import argparse
import json
from collections import Counter, defaultdict
from decimal import Decimal
from fractions import Fraction
from itertools import combinations
from math import comb
from pathlib import Path

from numpy.random import default_rng

DEFAULT_PANEL = Path(__file__).resolve().parents[1] / "configs/payment_panel.json"


def validate_cash(row, case):
    """Recompute receipt coverage and feasibility independently of the adapter."""
    costs = list(map(Decimal, case["costs"]))
    budget = Decimal(case["budget"])
    if not budget.is_finite() or budget < 0 or any(not v.is_finite() or v <= 0 for v in costs):
        raise ValueError("invalid panel prices")
    mask = row["mask"]
    if type(mask) is not int or not 0 <= mask < (1 << len(costs)):
        raise ValueError("invalid selection")
    selected = {f"o{j}" for j in range(len(costs)) if mask >> j & 1}
    if set(row["receipts"]) != selected or len(selected) != row["sellers"]:
        raise ValueError("receipt and selection mismatch")
    paid = {int(o[1:]): Decimal(v) for o, v in row["receipts"].items()}
    if any(not v.is_finite() or v < costs[j] for j, v in paid.items()):
        raise ValueError("invalid or insufficient payment")
    if sum(paid.values(), Decimal(0)) > budget:
        raise ValueError("budget exceeded")
    return costs, paid


def validate_panel(rows, panel, config):
    """Require each case/method/seed exactly once and replays of a branch to agree."""
    probabilities = {}
    for method, prob in config["methods"].items():
        seeds = config["seeds"]
        if prob is None:
            probabilities[method, seeds[0]] = 1
            continue
        prob = Fraction(prob)
        branches = {s: default_rng(s).random() < float(prob) for s in seeds}
        if len(set(branches.values())) != 2:
            raise ValueError("missing randomized branch")
        counts = Counter(branches.values())
        for seed, greedy in branches.items():
            probabilities[method, seed] = (prob if greedy else 1 - prob) / counts[greedy]
    expected = {(p["case_id"], m, s) for p in panel for m, s in probabilities}
    recorded = {}
    for row in rows:
        c, m, s = row["case"], row["method"], row["seed"]
        if (c, m, s) not in expected:
            raise ValueError("duplicate or unexpected receipt")
        expected.remove((c, m, s))
        prob = config["methods"][m]
        if prob:
            branch = (c, m, default_rng(s).random() < float(Fraction(prob)))
            outcome = (row["mask"], row["receipts"])
            if recorded.setdefault(branch, outcome) != outcome:
                raise ValueError("inconsistent branch")
    if expected:
        raise ValueError("incomplete receipts")
    return probabilities


def schedule(terms, tolerance=Fraction(1, 1000)):
    """Minimize requests for one contrast with arbitrary scores and a known fallback."""
    weights = sorted(((abs(Fraction(w)), bank, m) for bank, m, w in terms if m), reverse=True)
    radius = sum((w for w, _, _ in weights), Fraction()) / 2
    requests = []
    for w, bank, m in weights:
        if radius <= tolerance:
            break
        requests.append((bank, m))
        radius -= w / 2
    return requests, float(radius * 100)


def plan(
    inputs,
    receipts,
    heterogeneous=False,
    *,
    all_keys=None,
    config_path=DEFAULT_PANEL,
    margin_order="ask",
):
    config = json.loads(config_path.read_text())
    n, k = config["sellers"], config["shock_count"]
    draws = comb(n, k)
    budgets = config["budgets"]
    cases = {
        p["case_id"]: p
        for p in map(json.loads, (inputs / "selection/plans.jsonl").read_text().splitlines())
    }
    if len(cases) != len(budgets) * config["cases_per_budget"] or any(
        len(p["costs"]) != n for p in cases.values()
    ):
        raise ValueError("unexpected panel size")
    features = {}
    weights = {}
    panels = {}
    for budget in budgets:
        panel = [r for r in cases.values() if round(100 * r["budget_ratio"]) == budget]
        panels[budget] = panel
        if len(panel) != config["cases_per_budget"]:
            raise ValueError("incomplete budget")
        families = {r["dataset_family"] for r in panel}
        platforms = defaultdict(set)
        modes = defaultdict(set)
        counts = Counter()
        for r in panel:
            f, p, m = r["dataset_family"], r["platform"], r["price_mode"]
            platforms[f].add(p)
            modes[f, p].add(m)
            counts[f, p, m] += 1
        for r in panel:
            f, p, m = r["dataset_family"], r["platform"], r["price_mode"]
            weights[r["case_id"]] = Fraction(
                1, len(families) * len(platforms[f]) * len(modes[f, p]) * counts[f, p, m] * draws
            )
    visited = set()
    coefficients = defaultdict(Counter)
    changed = Counter()
    mass = Counter()
    for b in budgets:
        rows = list(map(json.loads, (receipts / f"payments-{b}.jsonl").read_text().splitlines()))
        probabilities = validate_panel(rows, panels[b], config)
        for r in rows:
            method = r["method"]
            key = f"{b}-{method}"
            case = r["case"]
            p = cases[case]
            if (
                not r["qualified"]
                or r["bank"] != p["bank_id"]
                or round(100 * p["budget_ratio"]) != b
            ):
                raise ValueError("unexpected receipt")
            w = weights[case] * probabilities[method, r["seed"]]
            mass[key] += draws * w
            costs, paid = validate_cash(r, p)
            total = sum(paid.values(), Decimal(0))
            asks = sum((costs[j] for j in paid), Decimal(0))
            rank = sorted(range(n), key=lambda j: (costs[j], j))
            if margin_order in ("higher", "lower"):
                bank = r["bank"]
                if bank not in features:
                    features[bank] = json.loads(
                        (inputs / "selection/games" / (bank + ".json")).read_text()
                    )["feature_tables"]
                values = features[bank][str(p["width"])]
                rank = sorted(
                    range(n), key=lambda j: (values[1 << j], j), reverse=margin_order == "lower"
                )
            elif margin_order != "ask":
                raise ValueError("invalid margin model")
            a = z = 0
            for j, v in paid.items():
                margin = (
                    Decimal(rank.index(j)) * Decimal(config["max_rank_margin"]) / (n - 1)
                    if heterogeneous
                    else Decimal(0)
                )
                scale = Decimal(config["shock_multiplier"]) * (1 - margin)
                a |= int(v >= scale * costs[j]) << j
                z |= int(total >= scale * asks) << j
            bank = r["bank"]
            delta = coefficients[key]
            for affected in combinations(range(n), k):
                keep = r["mask"] & ~sum(1 << j for j in affected)
                x, y = keep | a, keep | z
                if x:
                    visited.add((bank, x))
                if y:
                    visited.add((bank, y))
                if x != y:
                    delta[bank, x] += w
                    delta[bank, y] -= w
                    changed[key] += w
    if len(mass) != len(budgets) * len(config["methods"]) or set(mass.values()) != {1}:
        raise ValueError("panel weights do not sum to one")
    requests = set()
    results = {}
    for key, delta in coefficients.items():
        if sum(delta.values()) != 0:
            raise ValueError("unbalanced contrast")
        tv = sum(v for v in delta.values() if v > 0)
        if tv > changed[key]:
            raise ValueError("exceeds coupling bound")
        requests.update(k for k, v in delta.items() if v and k[1])
        results[key] = dict(
            switch=float(100 * changed[key]),
            tv=float(100 * tv),
            terms=[[bank, m, str(w)] for (bank, m), w in sorted(delta.items()) if w],
        )
    if all_keys is not None:
        all_keys.update(visited)
    return dict(
        all_nonempty=len(visited),
        needed_nonempty=len(requests),
        below_one=sum(v["tv"] < 1 for v in results.values()),
        comparisons=results,
    )


def score(result, study):
    scores = {}

    def get(bank, m):
        if bank not in scores:
            scores[bank] = json.loads((study / "evaluation/games" / (bank + ".json")).read_text())[
                "test_utility"
            ]
        return scores[bank][m]

    return {
        key: sum(
            50
            * float(Fraction(w))
            * (get(bank, m) + get(bank.replace("--forest", "--logistic"), m))
            for bank, m, w in row["terms"]
        )
        for key, row in result["comparisons"].items()
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("receipts", type=Path)
    parser.add_argument("--study", type=Path)
    parser.add_argument("--panel", type=Path, default=DEFAULT_PANEL)
    args = parser.parse_args()
    out = {}
    for name in ("equal", "ranked"):
        result = plan(args.inputs, args.receipts, name == "ranked", config_path=args.panel)
        if args.study:
            result["gaps"] = score(result, args.study)
        requested = set()
        for row in result["comparisons"].values():
            ids, row["radius_pp"] = schedule(row["terms"])
            requested.update(ids)
            row["queries"] = len(ids)
        result["union_tenth"] = len(requested)
        out[name] = result
    print(json.dumps(out, indent=2))
