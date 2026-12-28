"""Exact duplicate receipts from original coalition utilities, without revaluing a larger market."""

import csv
import io
import json
import sys
from fractions import Fraction as F
from itertools import combinations
from pathlib import Path
from statistics import mean


def marginals(h):
    if len(h) != 64:
        raise ValueError("expected all 64 coalitions")
    b = [sum(h[m | i] - h[m] for m in range(64) if not m & i) for i in (1, 2, 4, 8, 16, 32)]
    # All scores below are in units of 1/64 validation hits.
    d = [[0] * 6 for _ in b]
    for i, j in combinations(range(6), 2):
        a, c = 1 << i, 1 << j
        d[i][j] = d[j][i] = sum(
            h[m | a | c] - h[m | a] - h[m | c] + h[m] for m in range(64) if not m & (a | c)
        )
    return b, d


def payouts(scores, owners, i, h):
    cut = sorted(scores, reverse=True)[2]
    above = [o for o, x in zip(owners, scores, strict=True) if x > cut]
    tied = [o for o, x in zip(owners, scores, strict=True) if x == cut]
    draws = [above + list(t) for t in combinations(tied, 3 - len(above))]
    return (
        mean(F(row.count(i)) for row in draws),
        mean(F(h[sum(1 << o for o in set(row))]) for row in draws),
    )


def hits(scores, n):
    if len(scores) != 64 or any(
        not 0 <= s <= 1 or abs(s * n - round(s * n)) > 1e-9 for s in scores
    ):
        raise ValueError("nonintegral hits")
    return [round(s * n) for s in scores]


def evaluate(g):
    n = g["n"]
    v = hits(g["validation"], 4 * n // 5 - 3 * n // 5)
    t = hits(g["test"], n - 4 * n // 5)
    b, d = marginals(v)
    owners = list(range(6))
    for i in owners:
        before, acc = payouts([2 * x for x in b], owners, i, t)
        late = [2 * b[j] + d[i][j] for j in owners]
        pooled, _ = payouts(late, owners, i, t)
        late[i] = b[i]
        cap, _ = payouts(late, owners, i, t)
        after, test = payouts(late + [b[i]], owners + [i], i, t)
        yield dict(
            owner=i,
            delta=after - before,
            late=cap - before,
            pooled=pooled - before,
            test_hits=test - acc,
            original=b[i],
        )


def summarize(rows):
    sources = sorted({r["source"] for r in rows})
    groups = [[r for r in rows if r["source"] == s] for s in sources]
    if len(sources) != 18 or any(len(g) != 18 for g in groups):
        raise ValueError("incomplete")
    out = {}
    for field in ["delta", "late", "pooled"]:
        x = [r[field] for r in rows]
        z = [mean(max(F(0), r[field]) for r in g) for g in groups]
        out[field] = dict(
            gains=sum(a > 0 for a in x),
            losses=sum(a < 0 for a in x),
            net=float(mean(x)),
            positive_part=float(mean(z)),
            omit_range=[float((sum(z) - v) / 17) for v in (max(z), min(z))],
            cost_counts=[sum(a > c for a in x) for c in (F(0), F(1, 4), F(1, 2), F(3, 4), F(1))],
        )
    out["threshold_curve"] = [
        sum(sum(r["delta"] > 0 for r in g) >= k for g in groups) for k in range(1, 19)
    ]
    out["paired"] = dict(
        persist=sum(r["delta"] > 0 and r["late"] > 0 for r in rows),
        created=sum(r["delta"] <= 0 and r["late"] > 0 for r in rows),
        harm=sum(r["delta"] > 0 and r["test_hits"] < 0 for r in rows),
        late_negative_credit=sum(r["late"] > 0 and r["original"] < 0 for r in rows),
    )
    return out


def audit(root):
    games = json.loads((root / "uci_games.json").read_text())
    rows = [
        dict(source=k.split("-")[0], game=k, **r) for k, g in games.items() for r in evaluate(g)
    ]
    summary = summarize(rows)
    ref = json.loads((root / "uci_results.json").read_text())
    for src, counts in ref["sources"].items():
        group = [r for r in rows if r["source"] == src]
        if counts != dict(
            gains=sum(r["delta"] > 0 for r in group),
            late=sum(r["late"] > 0 for r in group),
            harm=sum(r["delta"] > 0 and r["test_hits"] < 0 for r in group),
        ):
            raise ValueError(src)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return {"receipts.csv": buf.getvalue(), "receipts.json": json.dumps(summary, indent=2) + "\n"}


if __name__ == "__main__":
    folder = Path(sys.argv[1]) / "audit_v1"
    for name, data in audit(folder).items():
        if "--verify" in sys.argv:
            if (folder / name).read_text() != data:
                raise ValueError(name)
        else:
            (folder / name).write_text(data)
