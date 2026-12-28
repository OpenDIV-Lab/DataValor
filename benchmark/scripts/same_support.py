"""Separate the effects of holding a population fixed and changing the discount policy."""

import json
import sys
from collections import defaultdict
from decimal import Decimal as D
from pathlib import Path

import numpy as np
from match_volume import mixture
from preference_audit import GRID, account, bids, build_registry, clear, decompose, plan


def run(root, cfg):
    plans = list(plan(root, cfg))
    common = set.intersection(
        *[
            {(k, i, s) for n, k, i, s, m, w, o, z, f in plans if z and n == name}
            for name in ["uniform", "ascending", "descending"]
        ]
    )
    bank = json.loads((root / "audit_v1/preferences.json").read_text())
    method = build_registry().create("mcafee")
    markets = defaultdict(list)
    for n, k, i, s, m, w, o, z, f in plans:
        if (k, i, s) not in common:
            continue
        grid = {}
        for j in GRID:
            case = bids(cfg, bank[k][i], m, s, w, j)
            grid[j] = (case, clear(method, case, 13))
        markets[n, k.rsplit("-", 2)[0]].append((k, i, s, m, w, o, z, f, grid))
    policies = {}
    for key, rows in markets.items():
        volumes = {j: sum(len(r[-1][j][1]["pairs"]) for r in rows) for j in GRID}
        target = sum(len(r[5][1]["pairs"]) for r in rows)
        policies[key] = mixture(volumes, target)
    test = json.loads((root / "audit_v1/realized.json").read_text())
    data = defaultdict(dict)
    for (name, src), rows in markets.items():
        p = policies[name, src]
        block = np.zeros((2, 9))
        for k, i, s, m, w, o, z, f, grid in rows:
            actual = bids(cfg, test[k], m, s, w, 1)

            def loss(pair):
                c, r = pair
                account(r, c, actual)
                return {
                    b: int(
                        sum(D(a) for payer, _, a in r["payments"] if payer == b) > actual.bids[b]
                    )
                    for b, _ in r["pairs"]
                }

            old = loss(o)
            block[0] += sum(prob * decompose(old, loss(grid[j])) for j, prob in p.items())
            block[1] += decompose(old, loss(z))
        if not np.allclose(block[:, 0], block[:, 1]):
            raise ValueError("mismatch")
        data[name][src] = dict(policy=p, counts=block.tolist(), markets=len(rows))
    out = {}
    for n, d in data.items():
        x = np.array([r["counts"] for r in d.values()])
        sample = np.random.default_rng(134).choice(x, (10000, len(x)), axis=0).sum(axis=1)

        def delta(z):
            return 100 * (z[..., 3] - z[..., 2]) / z[..., 0]

        ci = delta(sample)
        a, b = delta(x.sum(axis=0))
        out[n] = dict(
            source_gap=a,
            market_gap=b,
            contrast=b - a,
            ci=np.percentile(ci[:, 1] - ci[:, 0], [2.5, 97.5]).tolist(),
            blocks=d,
        )
    return out


if __name__ == "__main__":
    cfg = json.loads((Path(__file__).resolve().parents[1] / "configs/linked_v1.json").read_text())
    root = Path(sys.argv[1])
    dest = root / "audit_v1/support.json"
    data = json.dumps(run(root, cfg), indent=2, allow_nan=False) + "\n"
    if "--verify" in sys.argv:
        if dest.read_text() != data:
            raise ValueError("support drift")
    else:
        dest.write_text(data)
