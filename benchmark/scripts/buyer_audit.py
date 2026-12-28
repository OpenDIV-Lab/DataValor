"""Match volumes within sources, then separate common buyers and turnover."""

import json
import sys
from collections import defaultdict
from itertools import combinations, product
from pathlib import Path

import numpy as np
from linked_market import account, build_registry, clear, prices
from match_volume import GRID, market_grid, mixture


def vertices(x, target):
    for f in GRID:
        if x[f] == target:
            yield {f: 1}
    for a, b in combinations(GRID, 2):
        if (x[a] - target) * (x[b] - target) < 0:
            w = (target - x[a]) / (x[b] - x[a])
            yield {a: 1 - w, b: w}


def decompose(old, new):
    both = old.keys() & new.keys()
    return np.array(
        [
            len(old),
            len(new),
            sum(old.values()),
            sum(new.values()),
            len(both),
            sum(old[i] for i in both),
            sum(new[i] for i in both),
            sum(new[i] for i in new.keys() - both),
            sum(old[i] for i in old.keys() - both),
        ],
        float,
    )


def audit(cfg, root):
    v, h = [json.loads((root / (k + ".json")).read_text()) for k in ["validation", "halves"]]
    orders = market_grid(cfg, v, h)
    plan = defaultdict(dict)
    for key, mask, side, scale, f, c, r in orders:
        plan[v[key]["source"], key, mask, side, scale][f] = (c, r)
    weights = {}
    totals = {}
    for src in sorted(cfg["tasks"]):
        x = {
            f: sum(len(cell[f][1]["pairs"]) for k, cell in plan.items() if k[0] == src)
            for f in [-1] + GRID
        }
        totals[src] = x
        weights[src] = mixture(x, x[-1])
    pooled = {f: sum(z[f] for z in totals.values()) for f in [-1] + GRID}
    overall = mixture(pooled, pooled[-1])
    test = json.loads((root / "test.json").read_text())
    details = {}

    def losses(c, r):
        account(r, c, actual)
        return {
            b: int(
                sum(float(p) for payer, s, p in r["payments"] if payer == b) > float(actual.bids[b])
            )
            for b, _ in r["pairs"]
        }

    for (src, key, mask, side, scale), cell in plan.items():
        t = test[key]
        actual = prices(cfg, t[mask] - t[0], 1, scale)
        old = losses(*cell[-1])
        for f in GRID:
            item = details.setdefault(src, {}).setdefault(f, np.zeros(9))
            item += decompose(old, losses(*cell[f]))

    def stats(v):
        a, b, c, d, k, common_before, m, n, o = map(float, v)
        if abs(a - b) > 1e-7 or abs(d - c - (m - common_before + n - o)) > 1e-7:
            raise ValueError("decomposition")
        return dict(
            target=a,
            loss_old=100 * c / a,
            loss_new=100 * d / a,
            overlap=100 * k / a,
            common_old=100 * common_before / k if k else None,
            common_new=100 * m / k if k else None,
            price=100 * (m - common_before) / a,
            turnover=100 * (n - o) / a,
            gap=100 * (d - c) / a,
        )

    def mix(s, policy):
        return sum(w * details[s][f] for f, w in policy.items())

    local = {s: mix(s, w) for s, w in weights.items()}
    bounds = {}
    for s, x in totals.items():
        vals = [mix(s, p)[3] for p in vertices(x, x[-1])]
        bounds[s] = [min(vals), max(vals)]
    span = (
        (np.sum(list(bounds.values()), axis=0) - sum(z[2] for z in local.values()))
        * 100
        / pooled[-1]
    )
    matrix = np.stack(list(local.values()))
    samples = np.random.default_rng(1461).choice(matrix, (10000, len(matrix)), axis=0).sum(axis=1)
    ci = {
        k: np.percentile([stats(x)[k] for x in samples], [2.5, 97.5]).tolist()
        for k in ["gap", "price", "turnover"]
    }
    return dict(
        local=stats(matrix.sum(axis=0)),
        pooled=stats(sum(mix(s, overall) for s in totals)),
        bounds=span.tolist(),
        ci=ci,
        by_source={
            s: dict(
                **stats(local[s]),
                weights=w,
                bounds=bounds[s],
                counts={f: z.tolist() for f, z in details[s].items()},
            )
            for s, w in weights.items()
        },
    )


def stress(cfg, root):
    v, h, t = [
        json.loads((root / (k + ".json")).read_text()) for k in ["validation", "halves", "test"]
    ]
    from linked_market import value

    registry = build_registry()
    method = registry.create("mcafee")
    rows = defaultdict(list)
    for key in sorted(v):
        for side, u in enumerate(h[key]):
            mask = value(dict(v[key], validation=u), registry)["choices"]["shapley_exact"]
            for rate, n, shock in product([0.5, 1, 2], [3, 6, 9], [1, 1.1, 1.5]):
                z = dict(
                    cfg,
                    rates=[int(r * rate * 2) for r in cfg["rates"]],
                    asks=np.geomspace(0.5, 16, n).round(6).tolist(),
                )
                for scale in cfg["price_scales"]:
                    actual = prices(z, (t[key][mask] - t[key][0]) / 2, 1, scale * shock)

                    def run(g):
                        c = prices(z, (g[mask] - g[0]) / 2, 1, scale * shock)
                        r = clear(method, c, 13)
                        payments = {
                            b: sum(float(p) for actor, _, p in r["payments"] if actor == b)
                            for b, _ in r["pairs"]
                        }
                        loss = sum(payments[b] > float(actual.bids[b]) for b in payments)
                        surplus = sum(float(actual.bids[b] - c.asks[a]) for b, a in r["pairs"])
                        return len(payments), loss, surplus

                    rows[f"{rate}-{n}-{shock}"].append([run(u), run(h[key][1 - side])])

    def metric(m):
        return dict(matches=m[0], loss=100 * m[1] / m[0], surplus=m[2])

    return {
        k: dict(zip(["reuse", "separate"], map(metric, np.mean(r, axis=0)), strict=True))
        for k, r in rows.items()
    }


if __name__ == "__main__":
    cfg = json.loads((Path(__file__).resolve().parents[1] / "configs/linked_v1.json").read_text())
    root = Path(sys.argv[1])
    for name, func in [("buyers", audit), ("stress", stress)]:
        path = root / "audit_v1" / (name + ".json")
        data = json.dumps(func(cfg, root / "linked_v1"), indent=2, allow_nan=False) + "\n"
        if "--verify" in sys.argv:
            if path.read_text() != data:
                raise ValueError(name)
        else:
            path.write_text(data)
        print(name, flush=True)
