"""Separate a deterministic cap guarantee from the cost of imperfect identification."""

import json
import sys
from fractions import Fraction as F
from math import comb
from pathlib import Path
from statistics import mean

import numpy as np
from receipt_sensitivity import hits, marginals, payouts


def difference(g):
    n = g["n"]
    v = hits(g["validation"], 4 * n // 5 - 3 * n // 5)
    t = hits(g["test"], n - 4 * n // 5)
    scale = F(100, n - 4 * n // 5)
    b, d = marginals(v)
    ids = list(range(6))
    rows = []
    for i in ids:
        before, clean = payouts(b, ids, i, t)
        keep = [2 * b[j] + d[i][j] if j != i else b[i] for j in ids]
        two, unfiltered = payouts(keep + [b[i]], ids + [i], i, t)
        cap, late = payouts(keep, ids, i, t)
        if cap > two:
            raise ValueError("monotonicity")
        # A false alarm removes i's distinct offer. A random pair and random
        # choice of the removed member induce a uniform removed owner.
        rest = [j for j in ids if i != j]
        sub, _ = marginals([v[m & ~(1 << i)] for m in range(64)])
        _, false_early = payouts([sub[j] for j in rest], rest, i, t)
        _, false_late = payouts([b[j] for j in rest], rest, i, t)
        rows.append(
            dict(
                gain=int(two > before),
                avoided=max(F(0), two - before),
                false_loss=before,
                reduction=100 * (int(two > before) - int(cap > before)),
                early_true=scale * (clean - unfiltered),
                late_true=scale * (late - unfiltered),
                early_false=scale * (false_early - clean),
                late_false=scale * (false_late - clean),
            )
        )
    return rows


def audit(games):
    groups = {}
    for key, g in games.items():
        groups.setdefault(key.split("-")[0], []).extend(difference(g))
    if len(groups) != 18 or any(len(x) != 18 for x in groups.values()):
        raise ValueError("panel")
    blocks = {k: {m: float(mean(x[m] for x in v)) for m in v[0]} for k, v in groups.items()}
    out = {}
    for key in next(iter(blocks.values())):
        z = np.asarray([b[key] for b in blocks.values()])
        draws = np.random.default_rng(6179).choice(z, (20000, 18)).mean(axis=1)
        out[key] = dict(
            effect=float(z.mean()),
            interval=np.quantile(draws, [0.025, 0.975]).tolist(),
            low=float(z.min()),
            high=float(z.max()),
        )
    loss = out["false_loss"]["effect"]
    if loss != 0.5:
        raise ValueError("budget accounting")
    gaps = np.asarray([b["avoided"] for b in blocks.values()])
    def threshold(x):
        return loss / (loss + x)
    out["precision"] = dict(
        point=threshold(float(gaps.mean())),
        leave_one_out=[float(threshold((gaps.sum() - x) / 17)) for x in gaps],
    )
    gains = [sum(r["gain"] for r in block) for block in groups.values()]
    positives = sum(10 * g > 18 for g in gains)
    p = min(1, 2 * sum(comb(18, i) for i in range(min(positives, 18 - positives) + 1)) / 2**18)
    return dict(blocks=blocks, summary=out, primary_p=p, primary_bonferroni=2 * p)


if __name__ == "__main__":
    path = Path(sys.argv[1]) / "audit_v1"
    result = audit(json.loads((path / "uci_games.json").read_text()))
    target = path / "merge_risk.json"
    if "--verify" in sys.argv:
        if result != json.loads(target.read_text()):
            raise ValueError("merge audit")
    else:
        target.write_text(json.dumps(result, indent=2) + "\n")
