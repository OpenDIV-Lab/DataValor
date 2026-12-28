"""Replay a locally frozen disclosure experiment or rebuild from pinned UCI CSVs."""

import argparse
import hashlib
import json
from fractions import Fraction as F
from itertools import combinations
from math import comb
from pathlib import Path
from statistics import mean

from receipt_sensitivity import marginals


def fit(path, source, seeds, *, halves=False):
    import numpy as np
    import pandas as pd

    if hashlib.sha256(path.read_bytes()).hexdigest() != source["sha256"]:
        raise ValueError("source drift")
    raw = pd.read_csv(path, na_values=["?", "NA"], encoding="latin1")
    y = raw.pop(source["target"]).to_numpy(dtype=float)
    raw = raw.drop(columns=source["drop"])
    games = []
    for seed in seeds:
        ids = np.random.default_rng(seed).permutation(len(y))[:1200]
        train, val, test = np.split(ids, [len(ids) * 3 // 5, len(ids) * 4 // 5])
        # Public transformations are estimated only on the training pool.
        X = pd.get_dummies(raw.loc[ids], dtype=float).reindex(raw.index)
        X = X.reindex(columns=pd.get_dummies(raw.loc[train], dtype=float).columns)
        X = X.fillna(X.loc[train].median()).fillna(0).to_numpy(dtype=float)
        X = (X - X[train].mean(axis=0)) / np.maximum(X[train].std(axis=0), 1e-9)
        z = (y - y[train].mean()) / y[train].std()
        samples = (*np.array_split(val, 2), test) if halves else (val, test)
        for layout in ["random", "cluster"]:
            groups = np.array_split(
                train if layout == "random" else train[np.argsort(X[train, 0], kind="stable")], 6
            )

            def loss(m):
                if m:
                    rows = np.concatenate([g for j, g in enumerate(groups) if m >> j & 1])
                    w = np.linalg.solve(
                        X[rows].T @ X[rows] + np.eye(X.shape[1]), X[rows].T @ z[rows]
                    )
                return [
                    round(-1e6 * np.mean(np.abs(z[q] - (X[q] @ w if m else 0)))) for q in samples
                ]

            v, *rest, t = zip(*(loss(m) for m in range(64)), strict=True)
            games.append(
                dict(
                    seed=seed,
                    layout=layout,
                    validation=list(v),
                    test=list(t),
                    **({"fresh": list(rest[0])} if halves else {}),
                )
            )
    return games


def settle(scores, owners, i, test):
    positive = [x for x in scores if x > 0]
    if not positive:
        return F(0), F(test[0])
    cut = sorted(positive, reverse=True)[min(len(positive), 3) - 1]
    a = [o for x, o in zip(scores, owners, strict=True) if x > cut]
    ties = [o for x, o in zip(scores, owners, strict=True) if x == cut]
    draws = [a + list(u) for u in combinations(ties, min(3, len(positive)) - len(a))]
    return mean(F(d.count(i)) for d in draws), mean(
        F(test[sum(1 << o for o in set(d))]) for d in draws
    )


def trial(g):
    b, d = marginals(g["validation"])
    owners = list(range(6))
    out = []
    eligible = []
    for i in owners:
        rivals = sorted((b[j] for j in owners if j != i), reverse=True)
        act = b[i] > 2 * max(0, rivals[1])
        before, u = settle(b, owners, i, g["test"])
        after, v = settle(
            [b[i] if j == i else 2 * b[j] + d[i][j] for j in owners] + [b[i]],
            owners + [i],
            i,
            g["test"],
        )
        eligible.append(before)
        out.append((act, after - before, v - u))
    attempts = sum(a for a, _, _ in out)
    winner = (
        sum(e * r[1] for e, r in zip(eligible, out, strict=True)) * attempts / (sum(eligible) or 1)
    )
    # Exploratory rank control. Randomize uniformly within rank ties.
    ordered = sorted(b, reverse=True)

    def reward(score):
        return mean(out[i][1] for i in owners if b[i] == score)

    return dict(
        best=reward(ordered[0]),
        timed=sum(reward(x) for x in ordered[:attempts]),
        winner=winner,
        attempts=attempts,
        wins=sum(a and x > 0 for a, x, _ in out),
        losses=sum(a and x < 0 for a, x, _ in out),
        select=sum(x for a, x, _ in out if a),
        random=F(attempts, 6) * sum(x for _, x, _ in out),
        buyer_loss=-sum(y for a, _, y in out if a) / F(10**6),
    )


def summarize(plan, games):
    if set(plan["sources"]) != set(games):
        raise ValueError("source mismatch")
    blocks = {}
    for key, rows in games.items():
        if [(g["seed"], g["layout"]) for g in rows] != [
            (s, layout) for s in plan["seeds"] for layout in ["random", "cluster"]
        ]:
            raise ValueError("split mismatch")

        def group(subset):
            data = [trial(g) for g in subset]
            v = {k: sum(r[k] for r in data) for k in data[0]}
            n = len(data) * 6
            return dict(
                **{k: v[k] for k in ["attempts", "wins", "losses"]},
                **{k: float(v[k] / n) for k in ["select", "random", "winner", "buyer_loss"]},
                rank_only=float(v["best"] * v["attempts"] / len(data) / n),
                rank_timed=float(v["timed"] / n),
                gap=float((v["select"] - v["random"]) / n),
            )

        blocks[key] = {
            layout: group([g for g in rows if layout in ("all", g["layout"])])
            for layout in ["all", "random", "cluster"]
        }
    result = {}
    for layout in ["all", "random", "cluster"]:
        r = [b[layout] for b in blocks.values()]
        result[layout] = {
            k: (sum if k in ["attempts", "wins", "losses"] else mean)(x[k] for x in r) for k in r[0]
        }
    diffs = [b["all"]["gap"] for b in blocks.values()]
    n = sum(x != 0 for x in diffs)
    w = sum(x > 0 for x in diffs)
    result.update(
        positive=w,
        nonzero=n,
        p=min(1, 2 * sum(comb(n, j) for j in range(min(w, n - w) + 1)) / 2**n),
        blocks=blocks,
    )
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--raw", type=Path)
    p.add_argument("--verify", action="store_true")
    args = p.parse_args()
    folder = args.root / "audit_v1"
    plan = json.loads((folder / "disclosure_plan.json").read_text())

    def record(name, x):
        path = folder / ("disclosure_" + name + ".json")
        if args.verify:
            if json.loads(path.read_text()) != x:
                raise ValueError(name + " mismatch")
        else:
            path.write_text(json.dumps(x, indent=2) + "\n")

    if args.raw:
        games = {
            k: fit(args.raw / (k + ".csv"), v, plan["seeds"]) for k, v in plan["sources"].items()
        }
        record("games", games)
    else:
        games = json.loads((folder / "disclosure_games.json").read_text())
    record("results", summarize(plan, games))
