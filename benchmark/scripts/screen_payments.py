"""Run all six procurement rules and screen equal-spend contrasts without test data."""

import argparse
import json
from collections import defaultdict
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

from core_purchases import design_mean, generate_receipts
from delivery_resolution import switch_rate


def export(study, destination):
    games = destination / "selection/games"
    games.mkdir(parents=True, exist_ok=False)
    with (destination / "selection/plans.jsonl").open("w") as out:
        for line in (study / "selection/plans.jsonl").read_text().splitlines():
            r = json.loads(line)
            if r["partition"] != "feature_cluster" or r["model"] != "forest":
                continue
            print(
                json.dumps(
                    {
                        k: r[k]
                        for k in [
                            "case_id",
                            "bank_id",
                            "dataset_family",
                            "platform",
                            "price_mode",
                            "budget_ratio",
                            "budget",
                            "costs",
                            "width",
                            "partition",
                            "model",
                        ]
                    }
                ),
                file=out,
            )
            target = games / (r["bank_id"] + ".json")
            if not target.exists():
                g = json.loads((study / "selection/games" / target.name).read_text())
                target.write_text(
                    json.dumps(
                        dict(
                            owner_ids=g["owner_ids"],
                            feature_tables=g["feature_tables"],
                            sizes=[len(g["owner_rows"][o]) for o in g["owner_ids"]],
                        )
                    )
                )


def screen(root, output):
    plans = {
        p["case_id"]: p
        for p in map(json.loads, (root / "selection/plans.jsonl").read_text().splitlines())
    }
    sizes = {
        p.stem: json.loads(p.read_text())["sizes"]
        for p in (root / "selection/games").glob("*.json")
    }
    rates = {}
    runs = 0
    for b in [15, 35, 65]:
        file = output / f"payments-{b}.jsonl"
        generate_receipts(root, file, b / 100)
        grouped = defaultdict(list)
        for line in file.read_text().splitlines():
            r = json.loads(line)
            if not r["qualified"]:
                raise ValueError("invalid transaction")
            p = plans[r["case"]]
            costs = list(map(Decimal, p["costs"]))
            paid = {int(o[1:]): Decimal(c) for o, c in r["receipts"].items()}
            asks = sum((costs[j] for j in paid), Decimal(0))
            total = sum(paid.values(), Decimal(0))
            scale = Decimal("1.10")
            d = sum((v >= scale * costs[j]) != (total >= asks * scale) for j, v in paid.items())
            rate = switch_rate(len(costs), d, 2)
            weights = [1] * len(costs), list(map(float, costs)), sizes[r["bank"]]
            changed = []
            masses = [[], [], []]
            for i, j in combinations(range(len(costs)), 2):
                original = {a for a in paid if a not in (i, j) or paid[a] >= scale * costs[a]}
                split = {
                    a
                    for a in paid
                    if a not in (i, j) or total * costs[a] >= scale * costs[a] * asks
                }
                changed.append(original != split)
                for mass, w in zip(masses, weights, strict=True):
                    mass.append(w[i] * w[j])
            probabilities = [
                100 * sum(w for w, diff in zip(mass, changed, strict=True) if diff) / sum(mass)
                for mass in masses
            ]
            if abs(probabilities[0] - rate * 100) > 1e-10:
                raise ValueError(r["case"])
            grouped[r["method"]].append(
                dict(r, uniform=rate * 100, cost=probabilities[1], size=probabilities[2])
            )
            runs += 1
        for name, rows in grouped.items():
            rates[f"{b}-{name}"] = {
                k: mean(design_mean(rows, k).values()) for k in ("uniform", "cost", "size")
            }
    if runs != 37440 or len(rates) != 18:
        raise ValueError("incomplete panel")
    return dict(
        runs=runs,
        pairs=runs * 28,
        rates=rates,
        below_one={
            k: sum(float(v[k]) < 1 for v in rates.values()) for k in ("uniform", "cost", "size")
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("--export-from", type=Path)
    parser.add_argument("--receipts", type=Path)
    args = parser.parse_args()
    if args.export_from:
        export(args.export_from, args.inputs)
    else:
        with TemporaryDirectory() as tmp:
            output = Path(tmp)
            if args.receipts:
                args.receipts.mkdir(parents=True, exist_ok=False)
                output = args.receipts
            print(json.dumps(screen(args.inputs, output), indent=2))
