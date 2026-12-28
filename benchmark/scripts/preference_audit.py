"""Audit identities when buyers put different weights on underprediction."""

import json
import sys
from collections import defaultdict
from decimal import Decimal as D
from pathlib import Path

import numpy as np
from buyer_audit import GRID, decompose
from linked_market import TradeInput, account, build_registry, clear, prices, value


def bids(cfg, bank, m, scale, weights, factor):
    def score(mask, w):
        mse, under = bank[str(mask)]
        if not 0 <= under <= mse + 1e-12:
            raise ValueError("error components")
        return 1 / (1 + 2 * (w * under + (1 - w) * (mse - under)))

    c = prices(cfg, 0, 1, scale)
    b = {
        k: round(D(str(max(0, score(m, w) - score(0, w)))) * D(str(factor)) * rate, 6)
        for k, w, rate in zip(c.bids, weights, cfg["rates"], strict=True)
    }
    return TradeInput("model-license", tuple(b), tuple(c.asks), b, c.asks)


def plan(root, cfg):
    v, h = [
        json.loads((root / "linked_v1" / (n + ".json")).read_text())
        for n in ["validation", "halves"]
    ]
    inputs = json.loads((root / "audit_v1/preferences.json").read_text())
    registry = build_registry()
    method = registry.create("mcafee")
    w = [0.05, 0.2, 0.35, 0.65, 0.8, 0.95]
    for key in sorted(v):
        for side, u in enumerate(h[key]):
            mask = value(dict(v[key], validation=u), registry)["choices"]["shapley_exact"]
            for scale in cfg["price_scales"]:
                for variant, weights in [
                    ("uniform", [0.5] * 6),
                    ("ascending", w),
                    ("descending", w[::-1]),
                ]:

                    def run(i, factor):
                        c = bids(cfg, inputs[key][i], mask, scale, weights, factor)
                        return c, clear(method, c, 13)

                    old = run(1 - side, 1)
                    target = len(old[1]["pairs"])
                    new = None
                    if target:
                        for factor in reversed(GRID):
                            trial = run(side, factor)
                            if len(trial[1]["pairs"]) == target:
                                new = trial
                                break
                    yield (
                        variant,
                        key,
                        side,
                        scale,
                        mask,
                        weights,
                        old,
                        new,
                        factor if new else None,
                    )


def summarize(rows):
    counts = np.sum([r["counts"] for r in rows], axis=0)
    a, b, c, d, k, l0, m, n, o = counts
    if a != b or d - c != m - l0 + n - o:
        raise ValueError("accounting")
    return dict(
        markets=len(rows),
        switched=sum(r["counts"][0] != r["counts"][4] for r in rows),
        sales=a,
        replaced=a - k,
        share=100 * (a - k) / a,
        gap=100 * (d - c) / a,
        shared=100 * (m - l0) / a,
        turnover=100 * (n - o) / a,
    )


def audit(root, cfg):
    plans = list(plan(root, cfg))
    test = json.loads((root / "audit_v1/realized.json").read_text())
    rows = defaultdict(list)
    positive = defaultdict(int)
    for variant, key, side, scale, mask, w, old, new, factor in plans:
        positive[variant] += int(bool(old[1]["pairs"]))
        if not new:
            continue
        actual = bids(cfg, test[key], mask, scale, w, 1)

        def losses(c, r):
            account(r, c, actual)
            return {
                b: int(sum(D(p) for payer, s, p in r["payments"] if payer == b) > actual.bids[b])
                for b, _ in r["pairs"]
            }

        a, b = losses(*old), losses(*new)
        rows[variant].append(
            dict(
                market=f"{key}/{side}/{scale}",
                mask=mask,
                factor=factor,
                old=a,
                new=b,
                counts=decompose(a, b).tolist(),
            )
        )
    common = set.intersection(*[{r["market"] for r in rr} for rr in rows.values()])
    return {
        k: dict(
            positive=positive[k],
            available=summarize(rr),
            common=summarize([r for r in rr if r["market"] in common]),
            full_bid=summarize([r for r in rr if r["factor"] == 1]),
            rows=rr,
        )
        for k, rr in rows.items()
    }


if __name__ == "__main__":
    cfg = json.loads((Path(__file__).resolve().parents[1] / "configs/linked_v1.json").read_text())
    root = Path(sys.argv[1])
    data = json.dumps(audit(root, cfg), indent=2, allow_nan=False) + "\n"
    target = root / "audit_v1/preferences_results.json"
    if "--verify" in sys.argv:
        if target.read_text() != data:
            raise ValueError("preference replay")
    else:
        target.write_text(data)
