"""Independent score and payment checks, plus learner and tie sensitivity."""

import argparse
import gzip
import json
from fractions import Fraction
from math import comb, factorial
from pathlib import Path

import numpy as np
from overlap_games import load
from overlap_trial import read


def fit(x, y, seed):
    import pandas as pd
    from sklearn.metrics.pairwise import euclidean_distances
    from sklearn.preprocessing import StandardScaler

    idx = np.random.default_rng(seed).permutation(len(y))[:480]
    a, b = len(idx) * 3 // 5, len(idx) * 4 // 5
    raw = pd.get_dummies(x.iloc[idx[:a]], dtype=float)
    valid = pd.get_dummies(x.iloc[idx[a:b]], dtype=float).reindex(columns=raw.columns, fill_value=0)
    sx = StandardScaler().fit(raw.to_numpy())
    train = sx.transform(raw.to_numpy())
    val = sx.transform(valid.to_numpy())
    labels, target = y[idx[:a]], y[idx[a:b]]
    dist = euclidean_distances(val, train)
    # Label regression on a fixed low-dimensional training representation.
    from sklearn.decomposition import PCA

    proj = PCA(n_components=min(12, train.shape[1]), svd_solver="full").fit(train)
    z = np.column_stack([proj.transform(train), np.ones(a)])
    q = np.column_stack([proj.transform(val), np.ones(len(val))])
    Y = np.eye(int(labels.max()) + 1)[labels]
    majority = int((target == np.bincount(labels).argmax()).sum())

    def score(rows):
        if not len(rows):
            return [majority] * 3
        near = labels[rows[np.argsort(dist[:, rows], kind="stable")[:, :3]]]
        x1, x2, x3 = near.T
        vote = np.min(near, axis=1)
        vote[x1 == x2] = x1[x1 == x2]
        vote[x1 == x3] = x1[x1 == x3]
        vote[x2 == x3] = x2[x2 == x3]
        sub = z[rows]
        beta = np.linalg.solve(sub.T @ sub + np.eye(z.shape[1]), sub.T @ Y[rows])
        ridge = (q @ beta).argmax(axis=1)
        return [int((u == target).sum()) for u in (vote, x1, ridge)]

    owners = np.arange(a) % 8
    base = [score(np.flatnonzero((m >> owners) & 1)) for m in range(256)]
    extra = []
    for i in range(8):
        rows = np.flatnonzero(owners == i)
        cut = len(rows) // 2
        pieces = []
        for side in (0, 1):
            offers = np.zeros(a, bool)
            offers[rows[:cut]] = True
            offers[rows[cut + side :: 2]] = True
            pieces.append(
                [
                    score(np.flatnonzero(offers | ((m >> owners) & 1).astype(bool)))
                    for m in range(256)
                    if not m >> i & 1
                ]
            )
        extra.append(pieces)
    return dict(base=base, extra=extra)


def rebuild(root, raw):
    plan, games = read(root)
    src = json.loads((root / "audit_v1/uci_receipt.json").read_text())["included"]
    for k, r in src.items():
        x, y = load(raw / (k + ".zip"), r)
        for seed in plan["seeds"]:
            key = f"{k}-{seed}"
            z = fit(x, y, seed)
            original = games[key]
            for a, b in [(z["base"], original["base"]), (z["extra"], original["partial"]["50"])]:
                if not np.array_equal(np.array(a)[..., 0], np.array(b)[..., 0]):
                    raise ValueError("3NN drift")
            yield key, z


def scores(h):
    n = len(h).bit_length() - 1
    if n not in (8, 9) or len(h) != 1 << n:
        raise ValueError("incomplete game")
    # Group by coalition size, explicitly summing paired marginal differences.
    blocks = []
    for j in range(n):
        step = 1 << j
        pairs = h.reshape(-1, 2, step, *h.shape[1:])
        diffs = (pairs[:, 1] - pairs[:, 0]).reshape(1 << (n - 1), *h.shape[1:])
        factors = np.array(
            [factorial(n - 1) // comb(n - 1, k.bit_count()) for k in range(len(diffs))]
        )
        blocks.append([diffs.sum(axis=0), factors @ diffs])
    return np.asarray(blocks).swapaxes(0, 1)


def payout(row, owner):
    boundary = sorted(row, reverse=True)[2]
    own = [row[owner]] + list(row[8:])
    free = 3 - sum(int(x > boundary) for x in row)
    ties = sum(int(x == boundary) for x in row)
    share = Fraction(free, ties)
    return sum(int(x > boundary) for x in own) + share * sum(int(x == boundary) for x in own)


def expand(base, parts, i):
    out = []
    for m in range(512):
        left, right = m >> i & 1, m >> 8
        if left == right:
            out.append(base[m % 256])
        else:
            index = (m % 256 >> (i + 1)) * (1 << i) + m % (1 << i)
            out.append(parts[right][index])
    return np.asarray(out)


def verify(root, ref):
    plan, games = read(root)
    if set(ref) != set(games):
        raise ValueError("missing source")
    metrics = json.loads((root / "audit_v1/overlap_results.json").read_text())
    counts = {
        rule: {
            k: 0
            for k in (
                "3nn",
                "1nn",
                "ridge",
                "low_id",
                "high_id",
                "strict",
                "strict_n",
                "pooled_gain",
                "pooled_loss",
                "pooled_changed",
            )
        }
        for rule in ("banzhaf", "shapley")
    }
    checked = 0
    paired = {r: {s: 0 for s in metrics["blocks"][r + "_50_fixed"]} for r in counts}
    for key, g in games.items():
        z = ref[key]
        if not np.array_equal(np.array(z["base"])[:, 0], np.array(g["base"])[:, 0]):
            raise ValueError("baseline")
        before = scores(np.asarray(z["base"]))
        for i in range(8):
            both = expand(z["base"], z["extra"][i], i)
            after = scores(both)
            for j in range(3):
                if 2 * before[0, i, j] != after[0, i, j] + after[0, 8, j]:
                    raise ValueError("owner total")
            for q in plan["overlap_percent"]:
                side = g["partial"].get(str(q))
                parts = (
                    side[i]
                    if side
                    else [[g["base"][m | (1 << i)] for m in range(256) if not m >> i & 1]] * 2
                )
                table = expand(g["base"], parts, i)
                if q == 50 and not np.array_equal(table[:, 0], both[:, 0]):
                    raise ValueError("expanded game")
                b = scores(table)[0]
                if b[i, 0] + b[8, 0] != 2 * before[0, i, 0]:
                    raise ValueError("credit changed")
                checked += 1
            for r, rule in enumerate(counts):
                for j, name in enumerate(["3nn", "1nn", "ridge"]):
                    u, v = before[r, :, j], after[r, :, j]
                    counts[rule][name] += int(payout(v, i) > payout(u, i))
                u, v = before[r, :, 0], after[r, :, 0]
                paired[rule][key.split("-")[0]] += int(payout(v, i) > payout(u, i))
                pooled = v[:8].copy()
                pooled[i] += v[8]
                change = [payout(pooled, k) - payout(u, k) for k in range(8)]
                counts[rule]["pooled_gain"] += int(change[i] > 0)
                counts[rule]["pooled_loss"] += int(change[i] < 0)
                counts[rule]["pooled_changed"] += int(any(change))
                for label, d in (("low_id", 1), ("high_id", -1)):

                    def win(s, d=d, i=i):
                        return sum(
                            k in (i, 8)
                            for k in sorted(range(len(s)), key=lambda k: (-s[k], d * k))[:3]
                        )

                    counts[rule][label] += int(win(v) > win(u))

                def strict(s):
                    return sorted(s)[-3] > sorted(s)[-4]

                counts[rule]["strict_n"] += int(strict(u) and strict(v))
                counts[rule]["strict"] += int(
                    strict(u) and strict(v) and payout(v, i) > payout(u, i)
                )
    for rule, d in counts.items():
        for src, n in paired[rule].items():
            if n / 24 != metrics["blocks"][rule + "_50_fixed"][src]["gain"]:
                raise ValueError("paired task")
        if d["3nn"] != round(metrics["summary"][rule + "_50_fixed"]["gain"]["effect"] * 432):
            raise ValueError("receipts")
    return dict(checked=checked, counts=counts)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--raw", type=Path)
    p.add_argument("--verify", action="store_true")
    args = p.parse_args()
    file = args.root / "audit_v1/overlap_models.json.gz"
    if args.raw:
        buf = json.dumps(dict(rebuild(args.root, args.raw)), separators=(",", ":")).encode()
        if args.verify:
            if gzip.decompress(file.read_bytes()) != buf:
                raise ValueError("model drift")
        else:
            file.write_bytes(gzip.compress(buf, mtime=0))
    result = verify(args.root, json.loads(gzip.decompress(file.read_bytes())))
    target = file.with_name("overlap_checks.json")
    if args.verify:
        if json.loads(target.read_text()) != result:
            raise ValueError("check failure")
    else:
        target.write_text(json.dumps(result, indent=2) + "\n")
