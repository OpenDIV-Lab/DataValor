"""Exact seller identity audit with merged data and equal-price purchase slots."""

import json
import sys
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd
from datamechbench.models import ValuationCase
from datamechbench.runner import build_registry


def choices(u, owner, copies, method, registry, cap=False):
    ids = tuple(str(i) for i in range(5 + copies))

    def index(i):
        return int(i) if int(i) < 6 else owner

    def mask(group):
        return sum(1 << i for i in set(map(index, group)))

    game = ValuationCase("identity", ids, lambda group: u[mask(group)], "owner_game")
    scores = registry.create(method).evaluate(game.public, 13).scores
    raw = sum(scores[i] for i in ids if index(i) == owner)
    if cap:
        if abs(scores[str(owner)] - scores["6"]) > 1e-10:
            raise ValueError("asymmetric")
        ids = ids[:6]
        scores = {i: scores[i] for i in ids}
    out = {}
    for k in (2, 3, 4):
        threshold = sorted(scores.values(), reverse=True)[k - 1]
        above = [i for i in ids if scores[i] > threshold + 1e-12]
        tied = [i for i in ids if abs(scores[i] - threshold) <= 1e-12]
        draws = [above + list(g) for g in combinations(tied, k - len(above))]
        out[k] = [(mask(g), sum(index(i) == owner for i in g)) for g in draws]
    return raw, out


def run(root):
    linked = root / "linked_v1"
    games = json.loads((linked / "validation.json").read_text())
    registry = build_registry()
    rows = []
    for key, g in games.items():
        for method in ["banzhaf_exact", "shapley_exact"]:
            for i in range(6):
                raw, base = choices(g["validation"], i, 1, method, registry)
                new, after = choices(g["validation"], i, 2, method, registry)
                _, capped = choices(g["validation"], i, 2, method, registry, True)
                if method == "banzhaf_exact" and abs(new - raw) > 1e-10:
                    raise ValueError("duplicate identity")
                for k in base:
                    old = np.mean([v for m, v in base[k]])
                    pay = np.mean([v for m, v in after[k]])
                    rows.append(
                        dict(
                            source=g["source"],
                            key=key,
                            method=method,
                            owner=i,
                            slots=k,
                            raw_change=new - raw,
                            receipt_change=pay - old,
                            cap_gain=int(np.mean([v for m, v in capped[k]]) - old > 1e-10),
                            cap_changed=int(sorted(capped[k]) != sorted(base[k])),
                            profit=int(pay - old > 1e-10),
                            both=int(all(v == 2 for m, v in after[k])),
                            before=base[k],
                            after=after[k],
                        )
                    )
    test = json.loads((linked / "test.json").read_text())
    for r in rows:

        def score(field):
            return np.mean([test[r["key"]][m] for m, v in r[field]])

        r["test_change"] = 100 * (score("after") - score("before"))
    return pd.DataFrame(rows)


def summarize(df):
    out = {}
    for (name, k), g in df.groupby(["method", "slots"]):
        a = g.groupby("source").profit.mean()
        h = g[g.profit == 1]
        out[name + str(k)] = dict(
            total=len(g),
            capped_gains=int(g.cap_gain.sum()),
            cap_changed=int(g.cap_changed.sum()),
            gains=len(h),
            both=int(h.both.sum()),
            sources=int((a > 0).sum()),
            max_raw_delta=float(g.raw_change.abs().max()),
            mean_net=float(g.receipt_change.mean()),
            test_mean=float(h.test_change.mean()) if len(h) else None,
            harm=int((h.test_change < -1e-10).sum()),
        )
    return out


if __name__ == "__main__":
    root = Path(sys.argv[1])
    df = run(root)
    for name, data in [
        ("identities.csv", df.to_csv(index=False, float_format="%.11g")),
        ("identities.json", json.dumps(summarize(df), indent=2) + "\n"),
    ]:
        p = root / "audit_v1" / name
        if "--verify" in sys.argv:
            if data != p.read_text():
                raise ValueError(name)
        else:
            p.write_text(data)
