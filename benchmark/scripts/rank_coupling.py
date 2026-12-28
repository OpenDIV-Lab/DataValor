"""Enumerate all common assignments of listed price ranks to seller quality ranks."""

import csv
import json
import sys
from collections import Counter
from decimal import Decimal
from itertools import permutations
from pathlib import Path

import numpy as np
from independent_holdout import affordable_masks

RANKS = np.asarray(list(permutations(range(8))), dtype=np.int32)
BITS = 1 << np.arange(8)


def domain(profile):
    prices = sorted(map(Decimal, profile["reported_costs"].values()))
    if len(prices) != 8 or min(prices) <= 0:
        raise ValueError("eight positive prices required")
    budget = sum(prices) * Decimal("0.15")
    feasible = affordable_masks(prices, budget)
    scale = max(0, max(-p.as_tuple().exponent for p in prices))
    return (
        np.array([int(p * 10**scale) for p in prices]),
        int(budget * 10**scale),
        np.array(feasible),
    )


def choices(g, terms, rankings=RANKS):
    prices, budget, masks = terms
    sizes = np.array([len(g["owner_rows"][o]) for o in g["owner_ids"]])
    quality = np.array(g["validation_utility"])[BITS]
    # map increasing quality rank to seller, resolving ties by original ID
    sellers = np.argsort(quality, kind="stable")
    price_idx = rankings[:, np.argsort(sellers)]
    costs = prices[price_idx]
    ids = np.arange(len(costs))
    if int(prices.max()) * int(sizes.max()) >= 2**62:
        raise OverflowError
    # Order all ratios using integer cross-products and the canonical ID tie break.
    order = np.zeros(costs.shape, dtype=np.int8)
    for j in range(8):
        for i in range(j):
            beats = sizes[i] * costs[:, j] >= sizes[j] * costs[:, i]
            order[:, j] += beats
            order[:, i] += ~beats
    if np.any(np.diff(np.sort(order, axis=1), axis=1) != 1):
        raise ValueError("invalid ordering")
    left = np.full(len(ids), budget, dtype=np.int64)
    density = np.zeros_like(left)
    for j in np.argsort(order, axis=1).T:
        price = costs[ids, j]
        take = price <= left
        density += take * BITS[j]
        left -= price * take
    # Feasibility in rank space is independent of the assignment.
    feasible = BITS[np.argsort(price_idx, axis=1)] @ ((masks[:, None] & BITS) > 0).T.astype(
        np.int32
    )
    cover = []
    for table in g["feature_tables"].values():
        values = np.asarray(table)[feasible]
        cover.append(
            np.where(values >= values.max(axis=1)[:, None] - 1e-12, feasible, 256).min(axis=1)
        )
    return np.asarray(cover), density


def bounds(x):
    lo, hi = int(x.argmin()), int(x.argmax())
    return dict(
        low=round(float(x[lo]), 8),
        high=round(float(x[hi]), 8),
        uniform=round(float(x.mean()), 8),
        ascending=round(float(x[0]), 8),
        descending=round(float(x[-1]), 8),
        positive=int((x > 1e-10).sum()),
        low_index=lo,
        high_index=hi,
    )


def average_ties(quality, gaps):
    # Each class of permutations allocates the same set of ranks to each tie group.
    _, labels = np.unique(quality, return_inverse=True)
    keys = labels[np.argsort(RANKS, axis=1)] @ (8 ** np.arange(8))
    _, groups = np.unique(keys, return_inverse=True)
    return (np.bincount(groups, weights=gaps) / np.bincount(groups))[groups]


def run(study, *, export=None):
    profiles = json.loads((study / "price_profiles.json").read_text())
    counts = Counter(p["platform"] for p in profiles)
    terms = [(domain(p), 1 / (len(counts) * counts[p["platform"]])) for p in profiles]
    by = {}
    tied = []
    for file in sorted((study / "selection/games").glob("*feature_cluster*.json")):
        g = json.loads(file.read_text())
        key = g["dataset_family"]
        plans = [(choices(g, d), w) for d, w in terms]
        test = np.asarray(
            json.loads((study / "evaluation/games" / file.name).read_text())["test_utility"]
        )
        gap = sum(w * (test[a].mean(axis=0) - test[b]) for (a, b), w in plans) * 100
        by.setdefault(key, []).append(gap)
        tied.append(average_ties(np.asarray(g["validation_utility"])[BITS], gap))
    if len(by) != 13 or {len(v) for v in by.values()} != {6}:
        raise ValueError("missing games")
    means = np.asarray([np.mean(v, axis=0) for v in by.values()])
    pooled = means.mean(axis=0)
    # Spearman for two strict ranks; a tied ask receives a deterministic rank.
    delta = ((RANKS - np.arange(8)) ** 2).sum(axis=1)
    out = dict(
        assignments=len(RANKS),
        banks=78,
        profiles=len(profiles),
        common=bounds(pooled),
        random_tie=bounds(np.mean(tied, axis=0)),
        independent_sources=[float(means.min(axis=1).mean()), float(means.max(axis=1).mean())],
        per_source={k: bounds(v) for k, v in zip(by, means, strict=True)},
        zero_rank=[float(pooled[delta == 84].min()), float(pooled[delta == 84].max())],
        zero_count=int((delta == 84).sum()),
    )
    out["omissions"] = {k: bounds((pooled * 13 - v) / 12) for k, v in zip(by, means, strict=True)}
    if export is not None:
        export["leave_one_out"] = (13 * pooled - means) / 12
        export["tie_average"] = np.mean(tied, axis=0)
        export["by_source"] = means
    return out, pooled


if __name__ == "__main__":
    import io

    root = Path(sys.argv[1])
    summary, gaps = run(root / "independent_holdout_v1")
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["price_ranks_by_validation_rank", "gap_pp"])
    writer.writerows(("".join(map(str, p)), f"{v:.8f}") for p, v in zip(RANKS, gaps, strict=True))
    for file, data in [
        ("coupling.json", json.dumps(summary, indent=2) + "\n"),
        ("coupling.csv", buf.getvalue()),
    ]:
        target = root / "audit_v1" / file
        if "--verify" in sys.argv:
            if target.read_text() != data:
                raise ValueError(file)
        else:
            target.write_text(data)
