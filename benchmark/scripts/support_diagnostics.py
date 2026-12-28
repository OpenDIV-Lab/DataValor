"""Report paired uncertainty and quantify selection into exact-market comparisons."""

import json
import sys
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd
from core_purchases import METHODS


def run(root):
    folder = root / "audit_v1"
    pref, support = [
        json.loads((folder / (n + ".json")).read_text()) for n in ("preferences_results", "support")
    ]
    common = set.intersection(*[{r["market"] for r in cell["rows"]} for cell in pref.values()])
    rows = pd.read_csv(root / "linked_v1/volume.csv")
    rows = rows[rows.factor == -1].copy()
    keep = rows.apply(lambda r: f"{r.key}/{r.side}/{r.scale:g}" in common, axis=1)
    if keep.sum() != 125:
        raise ValueError("market keys")

    def describe(block):
        return dict(
            n=len(block),
            sales=float(block.matches.mean()),
            empty=float((block.matches == 0).mean()),
            loss=float(100 * block.losses.sum() / block.matches.sum()),
            sources=block.source.nunique(),
            surplus=float(block.surplus.mean()),
        )

    out = dict(
        included=describe(rows[keep]),
        excluded=describe(rows[~keep]),
        excluded_positive=describe(rows[~keep & (rows.matches > 0)]),
    )
    for name, d in support.items():
        src = list(d["blocks"])
        a = np.array([d["blocks"][s]["counts"] for s in src])

        def gap(x):
            return 100 * (x[..., 3] - x[..., 2]) / x[..., 0]

        draws = np.random.default_rng(134).choice(a, (10000, len(a)), axis=0).sum(axis=1)
        vals = gap(draws)
        out[name] = dict(
            intervals=np.percentile(vals, [2.5, 97.5], axis=0).T.tolist(),
            omissions={k: gap(a.sum(axis=0) - v).tolist() for k, v in zip(src, a, strict=True)},
        )
    df = pd.read_csv(folder / "listing_draws.csv")
    panel = df.groupby(["platform", "unit"])[METHODS].mean().groupby(level=0).mean()
    for n in range(1, 6):
        result = []
        for group in combinations(panel.index, n):
            scores = panel.loc[list(group)].mean()
            result.append(
                dict(
                    group=group,
                    top=scores.idxmax(),
                    resolved=sum(int(abs(x - y) > 0.05) for x, y in combinations(scores, 2)),
                )
            )
        out[str(n)] = dict(
            low=min(r["resolved"] for r in result),
            high=max(r["resolved"] for r in result),
            winners=sorted(set(r["top"] for r in result)),
            groups=result,
        )
    return out


if __name__ == "__main__":
    root = Path(sys.argv[1])
    dest = root / "audit_v1/sensitivity.json"
    data = json.dumps(run(root), indent=2, allow_nan=False) + "\n"
    if "--verify" in sys.argv:
        if dest.read_text() != data:
            raise ValueError("diagnostic drift")
    else:
        dest.write_text(data)
