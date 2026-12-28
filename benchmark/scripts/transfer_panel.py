"""Source-paired comparisons on common tests and nested training pools."""

import json
import sys
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import mean

import numpy as np
from datamechbench.feature_market_analysis import hierarchical_mean
from independent_holdout import affordable_masks


def choose(plan, game):
    costs = list(map(Decimal, plan["costs"]))
    budget = Decimal(plan["budget"])
    counts = [len(game["owner_rows"][o]) for o in game["owner_ids"]]
    masks = {"cover": plan["feature_mask"]}
    for name, key in [
        ("cheap", costs),
        ("density", [-Decimal(n) / c for n, c in zip(counts, costs, strict=True)]),
    ]:
        left = budget
        mask = 0
        for j in sorted(range(8), key=key.__getitem__):
            if costs[j] <= left:
                mask |= 1 << j
                left -= costs[j]
        masks[name] = mask
    options = affordable_masks(costs, budget)

    def price(m):
        return sum((c for j, c in enumerate(costs) if m >> j & 1), Decimal(0))

    masks["volume"] = max(
        options, key=lambda m: (sum(n for j, n in enumerate(counts) if m >> j & 1), -price(m), -m)
    )
    return masks, {k: float(price(m) / budget) for k, m in masks.items()}


def analyze(root):
    panels = defaultdict(list)
    indices = {}
    for folder, n in [
        ("nested_288", 288),
        ("nested_576", 576),
        ("transfer_1920", 1152),
        ("nested_1152", 1152),
    ]:
        base = root / folder
        games = {
            p.stem: json.loads(p.read_text()) for p in (base / "selection/games").glob("*.json")
        }
        for g in games.values():
            key = g["dataset_family"], g["split_seed"]
            value = (g["validation_indices"], g["test_indices"], g["source_hash"])
            if indices.setdefault(key, dict(common=value))["common"] != value:
                raise ValueError("evaluation rows differ")
            tr = set(g["train_indices"])
            if (
                len(tr) != n
                or indices[key].setdefault(n, tr) != tr
                or (n > 288 and not indices[key][n // 2] < tr)
            ):
                raise ValueError("training pool drift")
            sizes = [len(g["owner_rows"][o]) for o in g["owner_ids"]]
            if g["partition"] != "iid" and indices[key].setdefault(("sizes", n), sizes) != sizes:
                raise ValueError("size mismatch")
        rows = []
        for line in (base / "selection/plans.jsonl").read_text().splitlines():
            r = json.loads(line)
            if float(r["budget_ratio"]) != 0.15:
                continue
            r["masks"], r["spend"] = choose(r, games[r["bank_id"]])
            rows.append(r)
        tests = {
            p.stem: json.loads(p.read_text())["test_utility"]
            for p in (base / "evaluation/games").glob("*.json")
        }
        for r in rows:
            t = tests[r["bank_id"]]
            for k, m in r["masks"].items():
                r[k] = 100 * t[m]
                r[k + "_spend"] = 100 * r["spend"][k]
            r["diagnostic"] = 100 * t[r["validation_mask"]] - r["cover"]
            panels[n, r["partition"]].append(r)
    if len(indices) != 18 or len(panels) != 9 or any(len(v) != 1152 for v in panels.values()):
        raise ValueError("incomplete panel")
    results = {}
    for (n, part), rows in panels.items():
        if part != "feature_cluster":
            continue
        group = {}
        for metric in (
            "cheap",
            "density",
            "volume",
            "cover",
            "cheap_spend",
            "density_spend",
            "volume_spend",
            "cover_spend",
        ):
            group[metric] = mean(hierarchical_mean(rows, metric).values())
        for model in ["forest", "logistic", "both"]:

            def source(part, metric, model=model, n=n):
                return hierarchical_mean(
                    [r for r in panels[n, part] if model == "both" or r["model"] == model], metric
                )

            for rule in ("iid", "size_matched", "cheap", "volume", "density"):
                if rule in ("iid", "size_matched"):
                    a, b = source(part, "diagnostic"), source(rule, "diagnostic")
                else:
                    a, b = source(part, "cover"), source(part, rule)
                paired = {k: a[k] - b[k] for k in sorted(a)}
                group[model + "_" + rule] = mean(paired.values())
                group[model + "_" + rule + "_sources"] = paired
                x = np.array(list(paired.values()))
                draws = np.random.default_rng(74519).integers(6, size=(10000, 6))
                group[model + "_" + rule + "_interval"] = np.quantile(
                    x[draws].mean(axis=1), [0.025, 0.975]
                ).tolist()
        results[n] = group
    return results


if __name__ == "__main__":
    print(json.dumps(analyze(Path(sys.argv[1])), indent=2))
