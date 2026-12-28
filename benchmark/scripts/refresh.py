"""Audit stale scores, rival exit and information reuse in a downstream auction."""

import argparse
import json
from decimal import Decimal
from math import comb
from pathlib import Path

from disclosure_trial import fit, settle
from linked_market import account, build_registry, clear, prices
from receipt_sensitivity import marginals


def stale(games):
    results = {}
    for fresh in (False, True):
        for exit_one in (False, True):
            effects = []
            for source, group in games.items():
                for g in group:
                    orig = marginals(g["validation"])[0]
                    v = g["test" if fresh else "validation"]
                    for i in range(6):
                        rivals = [j for j in range(6) if j != i]
                        if orig[i] <= 2 * max(
                            0, sorted((orig[j] for j in rivals), reverse=True)[1]
                        ):
                            continue
                        for j in rivals if exit_one else [None]:
                            owners = [k for k in range(6) if k != j]
                            # A removed rival becomes a null player in the original game.
                            b, d = marginals(
                                v if j is None else [v[m & ~(1 << j)] for m in range(64)]
                            )
                            effects.append((source, restricted(b, d, i, owners)))
            vals = [x for _, x in effects]
            results[("fresh" if fresh else "same") + ("_exit" if exit_one else "")] = dict(
                trials=len(vals),
                wins=sum(x > 0 for x in vals),
                losses=sum(x < 0 for x in vals),
                per_opportunity=float(sum(vals) / (1440 * (5 if exit_one else 1))),
                blocks={
                    s: float(sum(x for k, x in effects if k == s) / (120 * (5 if exit_one else 1)))
                    for s in games
                },
            )
    return results


def restricted(b, d, i, owners):
    old = settle([b[k] for k in owners], owners, i, [0] * 64)[0]
    new = settle(
        [b[i] if j == i else 2 * b[j] + d[i][j] for j in owners] + [b[i]], owners + [i], i, [0] * 64
    )[0]
    return new - old


def clear_pair(game, cfg, method, scale, control):
    if "test" in game:
        raise ValueError("test leakage")
    v = game["validation"]
    m = 7 if control else max((j for j in range(64) if j.bit_count() == 3), key=v.__getitem__)

    def orders(u):
        c = prices(cfg, Decimal(u[m] - u[0]) / 1000000, 1, scale)
        return c, clear(method, c, 13)

    return m, [orders(game[k]) for k in ("validation", "fresh")]


def evaluate(games, cfg, control):
    method = build_registry().create("mcafee")
    blocks = {}
    for source, group in games.items():
        rows = []
        for g in group:
            for scale in cfg["price_scales"]:
                m, pair = clear_pair(
                    {k: v for k, v in g.items() if k != "test"}, cfg, method, scale, control
                )
                u = g["test"]
                actual = prices(cfg, Decimal(u[m] - u[0]) / 1000000, 1, scale)

                def losses(c, r):
                    account(r, c, actual)
                    return {
                        b: int(
                            sum(Decimal(x) for a, _, x in r["payments"] if a == b) > actual.bids[b]
                        )
                        for b, _ in r["pairs"]
                    }

                a, b = [losses(*p) for p in pair]
                rows.append(
                    dict(
                        sales_same=len(a),
                        sales_fresh=len(b),
                        loss_same=sum(a.values()),
                        loss_fresh=sum(b.values()),
                        shared=sum(a[k] - b[k] for k in a.keys() & b.keys()),
                        turnover=sum(a[k] for k in a.keys() - b.keys())
                        - sum(b[k] for k in b.keys() - a.keys()),
                    )
                )
        blocks[source] = {k: sum(r[k] for r in rows) for k in rows[0]}
    total = {k: sum(r[k] for r in blocks.values()) for k in rows[0]}
    diff = [r["loss_same"] - r["loss_fresh"] for r in blocks.values()]
    if sum(diff) != total["shared"] + total["turnover"]:
        raise ValueError("loss accounting")
    n = sum(x != 0 for x in diff)
    w = sum(x > 0 for x in diff)
    return dict(
        **total,
        markets=len(blocks) * len(rows),
        positive=w,
        nonzero=n,
        p=min(1, 2 * sum(comb(n, j) for j in range(min(w, n - w) + 1)) / 2**n),
        blocks=blocks,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--raw", type=Path)
    p.add_argument("--verify", action="store_true")
    args = p.parse_args()
    folder = args.root / "audit_v1"

    def read(n):
        return json.loads((folder / (n + ".json")).read_text())

    def save(n, x):
        if args.verify:
            if read(n) != x:
                raise ValueError(n)
        else:
            (folder / (n + ".json")).write_text(json.dumps(x, indent=2) + "\n")

    sources = read("disclosure_plan")["sources"]
    seeds = read("refresh_plan")["seeds"]
    if args.raw:
        games = {k: fit(args.raw / (k + ".csv"), v, seeds, halves=True) for k, v in sources.items()}
        save("refresh_games", games)
    else:
        games = read("refresh_games")
    if set(games) != set(sources) or any(
        [(g["seed"], g["layout"]) for g in group]
        != [(s, a) for s in seeds for a in ("random", "cluster")]
        for group in games.values()
    ):
        raise ValueError("panel mismatch")
    cfg = json.loads((Path(__file__).resolve().parents[1] / "configs/linked_v1.json").read_text())
    save(
        "refresh_results",
        dict(
            stale=stale(read("disclosure_games")),
            primary=evaluate(games, cfg, False),
            control=evaluate(games, cfg, True),
        ),
    )
