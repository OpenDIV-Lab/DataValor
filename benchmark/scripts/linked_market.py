"""Plan with validation only, seal the trades, then revalue each license on held-out outcomes."""

import argparse
import gzip
import hashlib
import json
from decimal import Decimal as D
from math import comb
from pathlib import Path

import numpy as np
import pandas as pd
from datamechbench.market_contract import (
    trading_payment_complete,
    validate_market_structure,
)
from datamechbench.models import TradeInput, ValuationCase
from datamechbench.runner import build_registry

OWNERS = tuple(f"o{i}" for i in range(6))
RULES = ("rows", "singleton", "shapley_exact", "banzhaf_exact", "leave_one_out", "joint")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def value(v, registry):
    if "test" in v:
        raise ValueError("test input in decision stage")
    u = v["validation"]
    if len(u) != 64 or not all(0 <= x <= 1 for x in u):
        raise ValueError("invalid validation game")
    game = ValuationCase(
        v["key"], OWNERS, lambda ids: u[sum(1 << int(o[1:]) for o in ids)], "owner_game"
    )
    rankings = dict(rows=v["sizes"], singleton=[u[1 << i] - u[0] for i in range(6)])
    for name in RULES[2:5]:
        scores = registry.create(name).evaluate(game.public, 13).scores
        rankings[name] = [scores[o] for o in OWNERS]
    for j in range(6):
        gains = [(m.bit_count(), u[m | 1 << j] - u[m]) for m in range(64) if not m >> j & 1]
        refs = [
            sum(vv / (6 * comb(5, k)) for k, vv in gains),
            sum(vv for _, vv in gains) / 32,
            u[63] - u[63 ^ (1 << j)],
        ]
        for name, ref in zip(RULES[2:5], refs, strict=True):
            if abs(rankings[name][j] - ref) > 1e-10:
                raise ValueError(("marginal mismatch", name, j))
    choices = {
        k: sum(1 << i for i in sorted(range(6), key=lambda j: (-scores[j], j))[:3])
        for k, scores in rankings.items()
    }
    choices["joint"] = max((m for m in range(64) if m.bit_count() == 3), key=u.__getitem__)
    return dict(
        scores=rankings,
        choices=choices,
        payments={
            k: {o: 1 for i, o in enumerate(OWNERS) if m >> i & 1} for k, m in choices.items()
        },
    )


def prices(cfg, gain, factor, scale):
    bids = {
        f"b{i}": round(D(str(max(0, gain))) * D(str(factor)) * r, 6)
        for i, r in enumerate(cfg["rates"])
    }
    asks = {f"s{i}": D(str(scale)) * D(str(x)) for i, x in enumerate(cfg["asks"])}
    return TradeInput("model-license", tuple(bids), tuple(asks), bids, asks)


def clear(method, case, seed):
    result = method.clear(case, seed)
    validate_market_structure(case, result)
    if not trading_payment_complete(result, method.spec.capabilities):
        raise ValueError("missing receipt")
    return dict(
        pairs=[[a.actor_id, a.counterparty_id] for a in result.allocations],
        payments=[[p.payer_id, p.payee_id, str(p.amount)] for p in result.payments],
    )


def plan(cfg, banks):
    registry = build_registry()
    methods = {name: registry.create(name) for name in cfg["traders"]}
    for key, v in sorted(banks.items()):
        selection = value(v, registry)
        for mask in sorted(set(selection["choices"].values())):
            gain = v["validation"][mask] - v["validation"][0]
            for scale in cfg["price_scales"]:
                for factor in cfg["bid_factors"]:
                    case = prices(cfg, gain, factor, scale)
                    methods_out = {}
                    for name, method in methods.items():
                        reps = cfg["lotteries"] if method.spec.stochastic else 1
                        seeds = [
                            int(hashlib.sha256(f"{key}:{scale}:{i}".encode()).hexdigest()[:8], 16)
                            for i in range(reps)
                        ]
                        methods_out[name] = [dict(seed=s, **clear(method, case, s)) for s in seeds]
                    yield dict(
                        key=key,
                        selection=selection,
                        mask=mask,
                        factor=factor,
                        scale=scale,
                        markets=methods_out,
                    )


def account(row, case, actual):
    buyers = [b for b, s in row["pairs"]]
    sellers = [s for b, s in row["pairs"]]
    if len(buyers) != len(set(buyers)) or len(sellers) != len(set(sellers)):
        raise ValueError("duplicate match")
    out = {}
    inc = {}
    for b, s, v in row["payments"]:
        d = D(v)
        if (
            not d.is_finite()
            or d < 0
            or b not in buyers + ["platform"]
            or s not in sellers + ["platform"]
            or b == s
        ):
            raise ValueError("invalid transfer")
        out[b] = out.get(b, D(0)) + d
        inc[s] = inc.get(s, D(0)) + d
    if not set(buyers) <= out.keys() or not set(sellers) <= inc.keys():
        raise ValueError("missing receipt")
    cost = sum((case.asks[s] for s in sellers), D(0))
    forecast = sum((case.bids[b] for b in buyers), D(0)) - cost
    realized = sum((actual.bids[b] for b in buyers), D(0)) - cost
    revenue = sum((out[b] for b in buyers), D(0)) - sum((inc[s] for s in sellers), D(0))
    optimum = sum(
        max(D(0), b - a)
        for b, a in zip(
            sorted(actual.bids.values(), reverse=True), sorted(case.asks.values()), strict=True
        )
    )
    if realized > optimum:
        raise ValueError("surplus exceeds optimum")
    return [
        float(x)
        for x in (
            len(buyers),
            forecast,
            realized,
            optimum,
            revenue,
            sum(case.bids[b] < out[b] for b in buyers),
            sum(actual.bids[b] < out[b] for b in buyers),
            sum(case.asks[s] > inc[s] for s in sellers),
            int(revenue < 0),
            int(realized < 0),
        )
    ]


def evaluate(cfg, banks, tests, records):
    expected = {f"{f}-{s}-{m}" for f in cfg["tasks"] for s in cfg["seeds"] for m in cfg["models"]}
    if set(banks) != expected or set(tests) != expected:
        raise ValueError("missing games")
    rows = []
    seen = set()
    decisions = {}
    for r in records:
        key = r["key"]
        v = banks[key]
        u = tests[key]
        if len(u) != 64 or not all(0 <= x <= 1 for x in u):
            raise ValueError("invalid test game")
        sel = r["selection"]
        if decisions.setdefault(key, sel) != sel or set(sel["choices"]) != set(RULES):
            raise ValueError("changed selection")
        mask = r["mask"]
        rules = [k for k, m in sel["choices"].items() if m == mask]
        if not rules or mask.bit_count() != 3 or not 0 < mask < 64:
            raise ValueError("invalid mask")
        if any(
            sel["payments"][k] != {o: 1 for j, o in enumerate(OWNERS) if mask >> j & 1}
            for k in rules
        ):
            raise ValueError("purchase receipts")
        factor = r["factor"]
        scale = r["scale"]
        entry = (key, mask, factor, scale)
        if entry in seen or factor not in cfg["bid_factors"] or scale not in cfg["price_scales"]:
            raise ValueError("duplicate or unexpected market")
        seen.add(entry)
        gain = v["validation"][mask] - v["validation"][0]
        case = prices(cfg, gain, factor, scale)
        actual = prices(cfg, u[mask] - u[0], 1, scale)
        if set(r["markets"]) != set(cfg["traders"]):
            raise ValueError("missing method")
        for name, obs in r["markets"].items():
            count = cfg["lotteries"] if name in ("sbba", "lottery_muda", "vickrey_muda") else 1
            if len(set(d["seed"] for d in obs)) != count or len(obs) != count:
                raise ValueError("invalid draws")
            metrics = np.mean([account(d, case, actual) for d in obs], axis=0)
            for rule in rules:
                rows.append(
                    [
                        v["source"],
                        key,
                        rule,
                        mask,
                        name,
                        factor,
                        scale,
                        100 * v["validation"][mask],
                        100 * u[mask],
                        *metrics,
                    ]
                )
    if len(rows) != len(expected) * len(RULES) * len(cfg["price_scales"]) * len(
        cfg["bid_factors"]
    ) * len(cfg["traders"]):
        raise ValueError("incomplete decisions")
    return pd.DataFrame(
        rows,
        columns="source key rule mask trader bid scale validation score matches forecast realized optimum revenue bid_loss test_loss seller_loss deficit negative_market".split(),
    )


def paired(series):
    x = series.to_numpy()
    n = int(np.count_nonzero(x))
    wins = int((x > 0).sum())
    p = min(1, 2 * sum(comb(n, k) for k in range(min(wins, n - wins) + 1)) / 2**n)
    return dict(
        mean=float(x.mean()),
        interval=np.quantile(
            np.random.default_rng(99317).choice(x, (10000, len(x))).mean(axis=1), [0.025, 0.975]
        ).tolist(),
        positive=wins,
        negative=n - wins,
        p=p,
        sources=series.to_dict(),
    )


def summarize(df):
    decisions = df.drop_duplicates(["key", "rule"])
    vals = decisions.groupby(["source", "rule"]).score.mean().unstack()
    mc = (
        df[(df.rule == "shapley_exact") & (df.trader == "mcafee")]
        .groupby(["source", "bid"])
        .realized.mean()
        .unstack()
    )
    primary = [paired(vals.shapley_exact - vals.rows), paired(mc[0.5] - mc[1])]
    lo, hi = sorted(primary, key=lambda x: x["p"])
    lo["holm"] = min(1, 2 * lo["p"])
    hi["holm"] = max(lo["holm"], hi["p"])
    summary = {}
    for (rule, name, bid), rows in df.groupby(["rule", "trader", "bid"]):
        m = rows.groupby("source").mean(numeric_only=True).mean().to_dict()
        m["loss_share"] = m["test_loss"] / m["matches"] if m["matches"] else None
        summary[f"{rule}-{name}-{bid:g}"] = m
    return dict(
        primary=primary,
        valuation=decisions.groupby("rule")[["validation", "score"]].mean().to_dict("index"),
        trade=summary,
    )


def main(cfg_path, root, phase):
    cfg = json.loads(cfg_path.read_text())
    val = root / "validation.json"
    banks = json.loads(val.read_text())
    decisions = root / "orders.jsonl.gz"
    seal = root / "seal.json"
    sources = [cfg_path, val, Path(__file__), decisions]
    if phase == "plan":
        if seal.exists() or decisions.exists():
            raise FileExistsError("plan already exists")
        with (
            decisions.open("xb") as fp,
            gzip.GzipFile(filename="", fileobj=fp, mode="wb", mtime=0) as gz,
        ):
            for row in plan(cfg, banks):
                gz.write((json.dumps(row, sort_keys=True) + "\n").encode())
        seal.write_text(json.dumps({p.name: sha(p) for p in sources}, indent=2) + "\n")
        return
    if json.loads(seal.read_text()) != {p.name: sha(p) for p in sources}:
        raise ValueError("planning inputs changed")
    with gzip.open(decisions) as gz:
        df = evaluate(cfg, banks, json.loads((root / "test.json").read_text()), map(json.loads, gz))
    result = json.dumps(summarize(df), indent=2, allow_nan=False) + "\n"
    csv = df.to_csv(index=False)
    for name, data in [("summary.json", result), ("settlements.csv", csv)]:
        if phase == "evaluate":
            (root / name).write_text(data)
        elif (root / name).read_text() != data:
            raise ValueError(name)
    print(len(df), "comparisons checked")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("root", type=Path)
    parser.add_argument("phase", choices=["plan", "evaluate", "verify"])
    args = parser.parse_args()
    main(args.config, args.root, args.phase)
