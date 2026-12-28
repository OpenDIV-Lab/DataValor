"""Transport the six original method pairs to distinct task panels. All contrasts are exploratory."""

import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean

import numpy as np
import pandas as pd
import yaml
from core_purchases import design_mean
from independent_holdout import affordable_masks
from independent_identity import sign
from linked_market import prices


def valuation(root):
    data = json.loads((root / "audit_v1/row_scores.json").read_text())
    if len(data) != 54:
        raise ValueError("valuation panel")
    out = defaultdict(lambda: defaultdict(list))

    def rank(scores, i):
        return sorted(range(6), key=lambda j: (-scores[j], j)).index(i)

    for key, cases in data.items():
        for i in range(6):
            for f in [2, 4]:
                for method, scores in cases[f"{i}/{f}"].items():
                    out[method][key.split("-")[0]].append(
                        (rank(cases["-1/1"][method], i) - rank(scores, i)) / 5
                    )
    if any(len(z) != 36 for blocks in out.values() for z in blocks.values()):
        raise ValueError("unbalanced replication")
    return {m: {k: mean(v) for k, v in blocks.items()} for m, blocks in out.items()}


def procurement(root):
    path = root / "independent_holdout_v1"
    plans = {
        p["case_id"]: p
        for p in map(json.loads, (path / "selection/plans.jsonl").read_text().splitlines())
    }
    games = {
        p.stem: json.loads(p.read_text())
        for p in (path / "selection/games").glob("*feature_cluster*.json")
    }
    utility = {}
    methods = defaultdict(list)
    for suffix in ["", "35", "65"]:
        for r in map(
            json.loads, (root / f"transfer_checks_v1/core{suffix}.jsonl").read_text().splitlines()
        ):
            p = plans[r["case"]]
            if r["method"] not in (
                "generalized_proportional_share",
                "jt_deterministic_eom",
                "cgl_randomized",
            ):
                continue
            if not r["qualified"]:
                raise ValueError("invalid purchase")
            if r["case"] not in utility:
                table = games[r["bank"]]["feature_tables"][str(p["width"])]
                possible = affordable_masks(p["costs"], p["budget"])
                utility[r["case"]] = table, possible, max(table[m] for m in possible)
            table, possible, best = utility[r["case"]]
            if r["mask"] not in possible or best <= 0:
                raise ValueError("oracle")
            methods[r["method"]].append(dict(r, score=table[r["mask"]] / best))
    if len(utility) != 3744:
        raise ValueError(len(utility))
    for rows in methods.values():
        if len({r["case"] for r in rows}) != len(utility):
            raise ValueError("missing paired case")
    return {m: design_mean(rows, "score") for m, rows in methods.items()}


def trading(root):
    cfg = json.loads((Path(__file__).resolve().parents[1] / "configs/linked_v1.json").read_text())
    path = root / "linked_v1"
    test = json.loads((path / "test.json").read_text())
    df = pd.read_csv(path / "settlements.csv")
    rows = df[
        (df.rule == "shapley_exact")
        & (df.bid == 1)
        & df.trader.isin(["trade_reduction", "mcafee", "sbba"])
    ]
    if len(rows) != 648 or rows.duplicated(["key", "trader", "scale"]).any():
        raise ValueError("market panel")
    usable = rows[rows.optimum > 0].copy()
    for r in rows.itertuples():
        t = test[r.key]
        c = prices(cfg, t[r.mask] - t[0], 1, r.scale)
        actual = sum(
            max(0, b - a)
            for b, a in zip(
                sorted(c.bids.values(), reverse=True), sorted(c.asks.values()), strict=True
            )
        )
        if abs(float(actual) - r.optimum) > 1e-8:
            raise ValueError("wrong optimum")
    usable["score"] = usable.realized / usable.optimum
    return (
        {m: z.groupby("source").score.mean().to_dict() for m, z in usable.groupby("trader")},
        len(usable) // 3,
        {m: z.groupby("source").realized.mean().to_dict() for m, z in rows.groupby("trader")},
    )


def compare(a, b, direction):
    if a.keys() != b.keys() or not a:
        raise ValueError("unpaired")
    delta = {k: round((a[k] - b[k]) * direction, 12) for k in sorted(a)}
    x = np.asarray(list(delta.values()))
    result = sign(list(delta.values()))
    draws = np.random.default_rng(3417).choice(x, (10000, len(x))).mean(axis=1)
    return dict(
        blocks=delta,
        sources=len(delta),
        effect=float(x.mean()),
        interval=np.quantile(draws, [0.025, 0.975]).tolist(),
        ties=int((x == 0).sum()),
        **result,
    )


def run(root):
    t, count, raw = trading(root)
    panels = dict(valuation=valuation(root), procurement=procurement(root), trading=t)
    cfg = yaml.safe_load(
        (Path(__file__).resolve().parents[1] / "configs/heldout_confirmatory.yaml").read_text()
    )
    out = {}
    for d in cfg["contrasts"]:
        v = panels[d["track"]]
        out[d["contrast_id"]] = compare(
            v[d["method_a"]], v[d["method_b"]], -1 if d["direction"] == "lower" else 1
        )
    maximum = 0.0
    for k, r in enumerate(sorted(out.values(), key=lambda r: r["p"])):
        maximum = max(maximum, min(1.0, (len(out) - k) * r["p"]))
        r["holm"] = maximum
    return dict(
        positive_surplus_markets=count,
        contrasts=out,
        raw_gap={m: mean(v[x] - raw["trade_reduction"][x] for x in v) for m, v in raw.items()},
    )


if __name__ == "__main__":
    root = Path(sys.argv[1])
    dest = root / "audit_v1/transport.json"
    data = json.dumps(run(root), indent=2, allow_nan=False) + "\n"
    if "--verify" in sys.argv:
        if dest.read_text() != data:
            raise ValueError("transfer drift")
    else:
        dest.write_text(data)
