"""Reserve a public reference subset before assigning sellers."""

import argparse
import gzip
import json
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
    cut = a // 5
    public = pd.get_dummies(x.iloc[idx[:cut]], dtype=float)
    sx = StandardScaler().fit(public.to_numpy())

    def transform(rows):
        data = pd.get_dummies(x.iloc[rows], dtype=float).reindex(
            columns=public.columns, fill_value=0
        )
        return sx.transform(data.to_numpy())

    train = transform(idx[cut:a])
    val = transform(idx[a:])
    labels, target = y[idx[cut:a]], y[idx[a:]]
    boundary = b - a
    a -= cut
    dist = euclidean_distances(val, train)
    # Label regression on a fixed low-dimensional training representation.
    from sklearn.decomposition import PCA

    proj = PCA(n_components=min(12, train.shape[1]), svd_solver="full").fit(
        sx.transform(public.to_numpy())
    )
    z = np.column_stack([proj.transform(train), np.ones(a)])
    q = np.column_stack([proj.transform(val), np.ones(len(val))])
    Y = np.eye(int(labels.max()) + 1)[labels]

    def hits(pred):
        equal = pred == target
        return [int(equal[:boundary].sum()), int(equal[boundary:].sum())]

    majority = hits(np.bincount(y[idx[:cut]]).argmax())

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
        return [hits(u) for u in (vote, x1, ridge)]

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
            if games[key]["n"] != min(len(y), 480):
                raise ValueError("size")
            yield key, z


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("raw", type=Path)
    args = p.parse_args()
    path = Path(__file__).with_name("public_hits.json.gz")
    buf = json.dumps(dict(rebuild(args.root, args.raw)), separators=(",", ":")).encode()
    if path.exists():
        if gzip.decompress(path.read_bytes()) != buf:
            raise ValueError("drift")
    else:
        path.write_bytes(gzip.compress(buf, mtime=0))
