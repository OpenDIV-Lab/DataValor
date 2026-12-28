"""Paired buyer accounting across auctions. Keep unmatched and zero-volume sources explicit."""

import hashlib
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal as D
from pathlib import Path

import numpy as np
from buyer_audit import GRID, decompose, mixture
from linked_market import account, build_registry, clear, prices, value


def evaluate(job):
    src, name, root, cfg = job
    v, h = [json.loads((root / (k + ".json")).read_text()) for k in ["validation", "halves"]]
    registry = build_registry()
    method = registry.create(name)
    count = cfg["lotteries"] if method.spec.stochastic else 1
    scenarios = []
    totals = dict.fromkeys([-1] + GRID, 0)
    for key in sorted(k for k in v if v[k]["source"] == src):
        for side, u in enumerate(h[key]):
            mask = value(dict(v[key], validation=u), registry)["choices"]["shapley_exact"]
            for scale in cfg["price_scales"]:
                for j in range(count):
                    seed = int(hashlib.sha256(f"{key}:{scale}:{j}".encode()).hexdigest()[:8], 16)
                    grid = {}
                    for factor in totals:
                        t = h[key][1 - side] if factor == -1 else u
                        case = prices(cfg, t[mask] - t[0], 1 if factor == -1 else factor, scale)
                        r = clear(method, case, seed)
                        totals[factor] += len(r["pairs"])
                        grid[factor] = (case, r)
                    scenarios.append((key, mask, scale, grid))
    rec = dict(
        source=src,
        method=name,
        target=totals[-1] / count,
        maximum=max(totals[f] for f in GRID) / count,
    )
    if not totals[-1] or totals[-1] > rec["maximum"] * count:
        return dict(**rec, status="empty" if not totals[-1] else "unreachable")
    w = mixture(totals, totals[-1])
    test = json.loads((root / "test.json").read_text())
    z = np.zeros(9)
    surplus = 0
    for key, mask, scale, grid in scenarios:
        t = test[key]
        actual = prices(cfg, t[mask] - t[0], 1, scale)

        def losses(f):
            case, r = grid[f]
            metrics = account(r, case, actual)
            return {
                b: int(sum(D(p) for payer, s, p in r["payments"] if payer == b) > actual.bids[b])
                for b, _ in r["pairs"]
            }, metrics[2]

        a, x = losses(-1)
        for f, prob in w.items():
            b, y = losses(f)
            z += prob * decompose(a, b) / count
            surplus += prob * (y - x) / count
    if abs(z[0] - z[1]) > 1e-8:
        raise ValueError("volume")
    return dict(**rec, status="matched", counts=z.tolist(), weights=w, surplus=surplus)


def aggregate(rows):
    eligible = [r for r in rows if r["status"] == "matched"]
    if not eligible:
        raise ValueError("no supported markets")
    a, b, c, d, k, l0, m, n, o = np.sum([r["counts"] for r in eligible], axis=0)
    if not np.isclose(a, b) or not np.isclose(d - c, m - l0 + n - o):
        raise ValueError("accounting")
    return dict(
        sources=len(eligible),
        sales=a,
        overlap=k / a * 100,
        change=100 * (d - c) / a,
        shared=100 * (m - l0) / a,
        turnover=100 * (n - o) / a,
        surplus=sum(r["surplus"] for r in eligible) / (36 * len(eligible)),
    )


def main(root):
    cfg = json.loads((Path(__file__).resolve().parents[1] / "configs/linked_v1.json").read_text())
    with ProcessPoolExecutor(max_workers=10) as pool:
        rows = list(
            pool.map(
                evaluate,
                [(s, n, root / "linked_v1", cfg) for s in cfg["tasks"] for n in cfg["traders"]],
            )
        )
    exclude = {r["source"] for r in rows if r["status"] != "matched"}
    out = dict(rows=rows, common_exclusions=sorted(exclude))
    for n in cfg["traders"]:
        part = [r for r in rows if r["method"] == n]
        out[n] = dict(
            available=aggregate(part),
            common=aggregate([r for r in part if r["source"] not in exclude]),
        )
    return out


if __name__ == "__main__":
    root = Path(sys.argv[1])
    target = root / "audit_v1/auctions.json"
    data = json.dumps(main(root), indent=2, allow_nan=False) + "\n"
    if "--verify" in sys.argv:
        if target.read_text() != data:
            raise ValueError("auction transfer")
    else:
        target.write_text(data)
