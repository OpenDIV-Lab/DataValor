"""Account for avoided empty purchases and compare transfers at equal committed spend."""

import json
import sys
from collections import defaultdict
from decimal import Decimal
from itertools import combinations
from pathlib import Path

import numpy as np
from core_purchases import design_mean


def decompose(study, checks, filename="core.jsonl", fallback=None):
    from fallback_sensitivity import majority_scores

    if fallback is None:
        fallback = majority_scores(study)
    tests = {
        p.stem: np.array(json.loads(p.read_text())["test_utility"])
        for p in (study / "evaluation/games").glob("*.json")
    }
    plans = {
        p["case_id"]: p
        for p in map(json.loads, (study / "selection/plans.jsonl").read_text().splitlines())
    }
    pairs = np.array([(1 << a) | (1 << b) for a, b in combinations(range(8), 2)])
    groups = defaultdict(list)
    for r in map(json.loads, (checks / filename).read_text().splitlines()):
        p = plans[r["case"]]
        if not r["qualified"]:
            raise ValueError("unqualified allocation")
        t = (tests[r["bank"]] + tests[r["bank"].replace("--forest", "--logistic")]) / 2
        costs = list(map(Decimal, p["costs"]))
        paid = {int(o[1:]): Decimal(c) for o, c in r["receipts"].items()}
        ask = sum((costs[j] for j in paid), Decimal(0))
        native = sum(paid.values(), Decimal(0))
        m = r["mask"]
        safe = sum(1 << j for j, c in paid.items() if c >= costs[j] * Decimal("1.10"))
        base = m & ~pairs
        actual = base | safe
        proportional = np.full_like(base, m) if native >= Decimal("1.10") * ask else base
        rescued = (base == 0) & (actual != 0)
        if np.any(base & ~actual):
            raise ValueError("delivery not nested")
        gap = t[actual] - t[base]
        alt = t.copy()
        alt[0] = fallback[p["dataset_family"], p["split_seed"]]
        groups[r["method"]].append(
            dict(
                r,
                original=100 * t[actual].mean(),
                empty_same=100 * (proportional == 0).mean(),
                multiple=100 * int(m.bit_count() > 1),
                majority_gap=100 * (alt[actual] - alt[base]).mean(),
                majority_same=100 * (alt[actual] - alt[proportional]).mean(),
                same=100 * t[proportional].mean(),
                gap=100 * gap.mean(),
                allocation=100 * (t[actual] - t[proportional]).mean(),
                avoided=100 * (gap * rescued).mean(),
                partial=100 * (gap * (base != 0)).mean(),
                empty_ask=100 * (base == 0).mean(),
                empty_native=100 * (actual == 0).mean(),
                ask_spend=100 * float(ask / Decimal(p["budget"])),
                different=100 * (actual != proportional).mean(),
            )
        )
    out = {}
    for name, rows in groups.items():
        result = {}
        for k in [
            "empty_same",
            "multiple",
            "majority_gap",
            "majority_same",
            "original",
            "same",
            "gap",
            "allocation",
            "avoided",
            "partial",
            "empty_ask",
            "empty_native",
            "ask_spend",
            "different",
        ]:
            by = design_mean(rows, k)
            x = np.array([by[f] for f in sorted(by)])
            result[k] = x.mean()
            if k in ["gap", "allocation"]:
                result[k + "_interval"] = np.quantile(
                    x[np.random.default_rng(74519).integers(13, size=(10000, 13))].mean(axis=1),
                    [0.025, 0.975],
                ).tolist()
        if abs(result["gap"] - result["avoided"] - result["partial"]) > 1e-10:
            raise ValueError("decomposition error")
        diff = result["different"]
        multi = result["multiple"]
        if diff > multi + 1e-10:
            raise ValueError("single seller delivery changed")
        result["conditional"] = 100 * result["allocation"] / diff if diff else None
        result["multi_changed"] = 100 * diff / multi if multi else None
        result["multi_effect"] = 100 * result["allocation"] / multi if multi else None
        result["changed_sources"] = len(set(r["dataset_family"] for r in rows if r["different"]))
        out[name] = result
    return out


if __name__ == "__main__":
    print(json.dumps(decompose(*map(Path, sys.argv[1:])), indent=2))
