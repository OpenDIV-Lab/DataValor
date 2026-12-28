"""Apply a volume-preserving bid policy to every market, with an explicit fallback."""

import json
import sys
from decimal import Decimal
from pathlib import Path

import numpy as np
from preference_audit import account, bids, decompose, plan


def intervals(blocks):
    x = np.asarray(blocks, dtype=int)
    if (x[:, 0] != x[:, 1]).any() or (
        x[:, 3] - x[:, 2] != x[:, 6] - x[:, 5] + x[:, 7] - x[:, 8]
    ).any():
        raise ValueError("market accounting mismatch")

    def gap(v):
        return 100 * (v[..., 3] - v[..., 2]) / v[..., 0]

    samples = np.random.default_rng(741).choice(x, (10000, len(x)), axis=0).sum(axis=1)
    keep = samples[:, 0] > 0
    y = x.sum(axis=0)
    if not y[0]:
        raise ValueError("no sales")
    return dict(
        sales=int(y[0]),
        old_losses=int(y[2]),
        new_losses=int(y[3]),
        gap=float(gap(y)),
        interval=np.quantile(gap(samples[keep]), [0.025, 0.975]).tolist(),
        empty_resamples=int((~keep).sum()),
        replaced=int(y[0] - y[4]),
    )


def audit(root, cfg):
    choices = list(plan(root, cfg))
    test = json.loads((root / "audit_v1/realized.json").read_text())
    out = {}
    for label in ("uniform", "ascending", "descending"):
        by = {k: np.zeros(9, dtype=int) for k in cfg["tasks"]}
        used = empty = retained = matched_sales = 0
        seen = set()
        for name, key, side, scale, mask, w, old, new, f in choices:
            if name != label:
                continue
            market = (key, side, scale)
            if market in seen:
                raise ValueError("duplicate market")
            seen.add(market)
            src = key.rsplit("-", 2)[0]
            if not old[1]["pairs"]:
                empty += 1
            elif new is None:
                retained += 1
            else:
                used += 1
                matched_sales += len(new[1]["pairs"])
            actual = bids(cfg, test[key], mask, scale, w, 1)

            def losses(pair):
                case, r = pair
                account(r, case, actual)
                return {
                    b: int(
                        sum(Decimal(p) for payer, _, p in r["payments"] if payer == b)
                        > actual.bids[b]
                    )
                    for b, _ in r["pairs"]
                }

            a = losses(old)
            b = losses(new) if new is not None else a
            if len(a) != len(b):
                raise ValueError("volume changed")
            by[src] += decompose(a, b).astype(int)
        if len(seen) != 432:
            raise ValueError("missing markets")
        out[label] = dict(
            matched=used,
            matched_sales=matched_sales,
            empty=empty,
            retained=retained,
            **intervals(list(by.values())),
            blocks={k: x.tolist() for k, x in by.items()},
        )
    return out


if __name__ == "__main__":
    root = Path(sys.argv[1])
    cfg = json.loads((Path(__file__).resolve().parents[1] / "configs/linked_v1.json").read_text())
    data = json.dumps(audit(root, cfg), indent=2) + "\n"
    dest = root / "audit_v1/fallback.json"
    if "--verify" in sys.argv:
        if dest.read_text() != data:
            raise ValueError("fallback mismatch")
    else:
        dest.write_text(data)
