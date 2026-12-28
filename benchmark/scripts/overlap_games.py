"""Exact 3NN games for two partially overlapping offers with fixed union."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from independent_games import load
from sklearn.metrics.pairwise import euclidean_distances
from sklearn.preprocessing import StandardScaler


def split_rows(rows, q):
    n = len(rows) * q // 100
    return (np.r_[rows[:n], rows[n::2]], np.r_[rows[:n], rows[n + 1 :: 2]])


def build(x, y, seed, plan):
    idx = np.random.default_rng(seed).permutation(len(y))[: plan["cap"]]
    a, b = 3 * len(idx) // 5, 4 * len(idx) // 5
    train = pd.get_dummies(x.iloc[idx[:a]], dtype=float)
    query = pd.get_dummies(x.iloc[idx[a:]], dtype=float).reindex(
        columns=train.columns, fill_value=0
    )
    scaler = StandardScaler().fit(train.to_numpy())
    z = scaler.transform(train.to_numpy())
    q = scaler.transform(query.to_numpy())
    order = np.argsort(euclidean_distances(q, z), axis=1, kind="stable")
    rank = np.argsort(order, axis=1)
    labels = y[idx]
    near_labels = labels[order]
    sentinel = np.full((len(q), 3), a, dtype=int)

    def nearest(rows):
        if len(rows) < 3:
            raise ValueError("need three neighbors")
        return np.sort(rank[:, rows], axis=1)[:, :3]

    def merge(left, right):
        return np.sort(
            np.concatenate((left, np.broadcast_to(right, left.shape)), axis=-1), axis=-1
        )[..., :3]

    def hits(neighbors):
        neighbor_labels = near_labels[np.arange(len(q))[:, None], neighbors]
        u, v, w = np.moveaxis(neighbor_labels, -1, 0)
        pred = np.where(
            (u == v) | (u == w), u, np.where(v == w, v, np.minimum(np.minimum(u, v), w))
        )
        hit = pred == labels[a:]
        return np.stack((hit[..., : b - a].sum(axis=-1), hit[..., b - a :].sum(axis=-1)), axis=-1)

    rows = [np.arange(i, a, 8) for i in range(8)]
    base = sentinel[None, ...]
    for r in rows:
        base = np.concatenate((base, merge(base, nearest(r))))
    null = labels[a:] == np.bincount(labels[:a]).argmax()
    counts = np.vstack(([null[: b - a].sum(), null[b - a :].sum()], hits(base[1:])))
    partial = {}
    for pct in plan["overlap_percent"]:
        if pct == 100:
            continue
        partial[str(pct)] = []
        for i, r in enumerate(rows):
            avail = base[(np.arange(256) & (1 << i)) == 0]
            partial[str(pct)].append(
                [hits(merge(avail, nearest(piece))).tolist() for piece in split_rows(r, pct)]
            )
    return dict(
        n=len(idx),
        split=hashlib.sha256(idx.astype("<i8").tobytes()).hexdigest(),
        base=counts.tolist(),
        partial=partial,
    )


def rebuild(root, raw):
    folder = root / "audit_v1"
    plan = json.loads((folder / "overlap_plan.json").read_text())
    receipt = json.loads((folder / "uci_receipt.json").read_text())
    for source, r in receipt["included"].items():
        x, y = load(raw / (source + ".zip"), r)
        for seed in plan["seeds"]:
            yield f"{source}-{seed}", build(x, y, seed, plan)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("raw", type=Path)
    p.add_argument("--verify", action="store_true")
    args = p.parse_args()
    path = args.root / "audit_v1/overlap_games.json.gz"
    buf = json.dumps(dict(rebuild(args.root, args.raw)), separators=(",", ":")).encode()
    if args.verify:
        if gzip.decompress(path.read_bytes()) != buf:
            raise ValueError("overlap drift")
    else:
        path.write_bytes(gzip.compress(buf, mtime=0))
