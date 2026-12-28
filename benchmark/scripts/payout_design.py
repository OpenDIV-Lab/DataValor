"""Post-hoc payment sensitivity for the fixed-union study. Exact tie averages."""

import argparse
import json
from collections import defaultdict
from fractions import Fraction as F
from pathlib import Path

import numpy as np
from overlap_trial import expand, read, weights


def payment(scores, mode):
    # All schedules spend three units. Average the pay of the positions in each tie.
    if mode == "proportional":
        positive = [max(0, x) for x in scores]
        return [F(3 * x, sum(positive)) if sum(positive) else F(3, len(scores)) for x in positive]
    if mode == "tiered":
        schedule = [F(3, 2), F(1), F(1, 2)]
    else:
        k = int(mode)
        if not 1 <= k <= len(scores):
            raise ValueError("slots")
        schedule = [F(3, k)] * k
    order = sorted(scores, reverse=True)
    return [
        sum(schedule[order.index(x) : order.index(x) + order.count(x)], F()) / order.count(x)
        for x in scores
    ]


def trial(root):
    _, games = read(root)
    summary = defaultdict(
        lambda: defaultdict(
            lambda: dict(gain=0, loss=0, rivals_only=0, gain_over_tenth=0, mean_change=F())
        )
    )
    for key, g in games.items():
        for rule in ("banzhaf", "shapley"):
            old = (weights(8, rule) @ np.array(g["base"])[:, 0]).tolist()
            for i in range(8):
                new = (weights(9, rule) @ expand(g, i, 50)[:, 0]).tolist()
                pooled = new[:8]
                pooled[i] += new[8]
                for mode in ["1", "2", "3", "4", "5", "6", "tiered", "proportional", "pool3"]:
                    schedule = "3" if mode == "pool3" else mode
                    x = payment(old, schedule)
                    y = payment(pooled if mode == "pool3" else new, schedule)
                    if len(y) == 9:
                        y[i] += y.pop()
                    if sum(x) != 3 or sum(y) != 3:
                        raise ValueError("spending")
                    counter = summary[rule][mode]
                    counter["gain_over_tenth"] += int(y[i] - x[i] > F(1, 10))
                    counter["mean_change"] += (y[i] - x[i]) / 432
                    counter["gain"] += int(y[i] > x[i])
                    counter["loss"] += int(y[i] < x[i])
                    counter["rivals_only"] += int(y[i] == x[i] and y != x)
    for rule, rows in summary.items():
        ref = json.loads((root / "audit_v1/overlap_checks.json").read_text())["counts"][rule]
        if (
            rows["3"]["gain"] != ref["3nn"]
            or sum(rows["pool3"][k] for k in ("gain", "loss", "rivals_only"))
            != ref["pooled_changed"]
            or rows["pool3"]["gain"] != ref["pooled_gain"]
            or rows["pool3"]["loss"] != ref["pooled_loss"]
        ):
            raise ValueError("reference")
        for v in rows.values():
            v["mean_change"] = round(float(v["mean_change"]), 8)
    return dict(summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--verify", action="store_true")
    args = p.parse_args()
    result = trial(args.root)
    f = args.root / "audit_v1/payout_design.json"
    if args.verify:
        if json.loads(f.read_text()) != result:
            raise ValueError("payout drift")
    else:
        f.write_text(json.dumps(result, indent=2) + "\n")
