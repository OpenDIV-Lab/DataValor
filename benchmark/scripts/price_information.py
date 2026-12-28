"""Bound the coverage advantage after observing some sellers' relative quality."""

import argparse
import csv
import json
from itertools import combinations
from math import factorial
from pathlib import Path

import numpy as np


def load(path):
    with path.open() as inp:
        data = [
            (r["price_ranks_by_validation_rank"], float(r["gap_pp"])) for r in csv.DictReader(inp)
        ]
    if (
        len(data) != factorial(8)
        or len({s for s, _ in data}) != len(data)
        or any(sorted(s) != list("01234567") or not np.isfinite(v) for s, v in data)
    ):
        raise ValueError("expected each assignment once")
    # Columns now correspond to ascending price, values to validation rank.
    return np.argsort([[int(k) for k in s] for s, _ in data], axis=1), np.array(
        [v for _, v in data]
    )


def interval(q, g, pattern):
    if len(pattern) != q.shape[1] or set(pattern) - set("01234567?"):
        raise ValueError("one quality rank or ? per price position")
    keep = np.ones(len(g), dtype=bool)
    for j, x in enumerate(pattern):
        if x != "?":
            keep &= q[:, j] == int(x)
    if not keep.any():
        raise ValueError("inconsistent observations")

    def witness(i):
        return "".join(map(str, q[np.flatnonzero(keep)[i]]))

    a = g[keep]
    return dict(
        count=len(a),
        low=float(a.min()),
        high=float(a.max()),
        low_witness=witness(a.argmin()),
        high_witness=witness(a.argmax()),
    )


def frontier(q, g, upper=None):
    # Bucket each permutation by the ordered tuple of observed ranks.
    n = q.shape[1]

    def score(subset):
        keys = np.zeros(len(g), dtype=np.int64)
        for j in subset:
            keys = n * keys + q[:, j]
        _, ids = np.unique(keys, return_inverse=True)
        lo = np.full(ids.max() + 1, np.inf)
        hi = -lo.copy()
        np.minimum.at(lo, ids, g)
        np.maximum.at(hi, ids, g if upper is None else upper)
        return dict(
            prices=list(subset),
            groups=len(lo),
            positive=int((lo > 0).sum()),
            negative=int((hi < 0).sum()),
            resolved=int(((lo > 0) | (hi < 0)).sum()),
            max_width=round(float((hi - lo).max()), 8),
        )

    out = {}
    for k in range(n):
        rows = [score(s) for s in combinations(range(n), k)]
        out[str(k)] = dict(
            best=max(rows, key=lambda x: x["resolved"]), cheapest=rows[0], dearest=rows[-1]
        )
    return out


def assess(q, g, arrays):
    low = np.minimum.reduce([g, arrays["leave_one_out"].min(axis=0), arrays["tie_average"]])
    high = np.maximum.reduce([g, arrays["leave_one_out"].max(axis=0), arrays["tie_average"]])
    examples = {}
    for s in ["01??????", "76??????", "012?????", "765?????"]:
        mask = np.ones(len(q), dtype=bool)
        for j, x in enumerate(s):
            if x != "?":
                mask &= q[:, j] == int(x)
        a = arrays["by_source"][:, mask]
        examples[s] = dict(
            **interval(q, g, s),
            sensitivity_min=round(float(low[mask].min()), 8),
            sensitivity_max=round(float(high[mask].max()), 8),
            positive_sources=int((a.min(axis=1) > 0).sum()),
            negative_sources=int((a.max(axis=1) < 0).sum()),
        )
    return dict(frontier=frontier(q, g), sensitivity=frontier(q, low, high), examples=examples)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--known", help="quality ranks, cheapest first, e.g. 01??????")
    mode.add_argument("--verify", action="store_true")
    args = p.parse_args()
    path = args.root / "audit_v1"
    q, g = load(path / "coupling.csv")
    if args.known is not None:
        print(json.dumps(interval(q, g, args.known), indent=2))
    else:
        from rank_coupling import RANKS, run

        arrays = {}
        _, raw = run(args.root / "independent_holdout_v1", export=arrays)
        if not np.array_equal(np.argsort(RANKS, axis=1), q) or not np.allclose(
            g, raw, rtol=0, atol=5.01e-9
        ):
            raise ValueError("price input drift")
        out = assess(q, g, arrays)
        target = path / "price_information.json"
        if args.verify:
            if json.loads(target.read_text()) != out:
                raise ValueError("frontier mismatch")
        else:
            target.write_text(json.dumps(out, indent=2) + "\n")
