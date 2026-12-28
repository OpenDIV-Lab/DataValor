"""Follow one fixed union from owner receipts to customers. Replay from integer hits."""

import argparse
import gzip
import hashlib
import json
from collections import defaultdict
from fractions import Fraction as F
from functools import lru_cache
from itertools import combinations
from math import comb, factorial
from pathlib import Path
from statistics import mean

import numpy as np
from linked_market import account, build_registry, clear, prices


@lru_cache(None)
def weights(n, rule):
    if rule not in ("banzhaf", "shapley"):
        raise ValueError(rule)
    matrix = np.zeros((n, 1 << n), dtype=np.int64)
    for i in range(n):
        for m in range(1 << n):
            if m >> i & 1:
                continue
            k = m.bit_count()
            w = 1 if rule == "banzhaf" else factorial(k) * factorial(n - k - 1)
            matrix[i, m] = -w
            matrix[i, m | 1 << i] = w
    return matrix


def winners(scores, positive):
    ids = [i for i, s in enumerate(scores) if not positive or s > 0]
    if len(ids) <= 3:
        return [sum(1 << i for i in ids)]
    cutoff = sorted((scores[i] for i in ids), reverse=True)[2]
    sure = [i for i in ids if scores[i] > cutoff]
    return [
        sum(1 << j for j in sure + list(pair))
        for pair in combinations([i for i in ids if scores[i] == cutoff], 3 - len(sure))
    ]


def expand(game, i, q):
    base = np.asarray(game["base"], dtype=np.int64)
    if base.shape != (256, 2) or not 0 <= i < 8:
        raise ValueError("game")
    no = np.arange(256)[(np.arange(256) & (1 << i)) == 0]
    both = no | (1 << i)
    out = np.vstack((base, base))
    out[256 + both] = base[both]
    if q == 100:
        out[256 + no] = base[both]
    else:
        out[both], out[256 + no] = game["partial"][str(q)][i]
    return out


def market(cfg):
    method = build_registry().create("mcafee")

    @lru_cache(None)
    def settle(v, t):
        case = prices(cfg, float(v), 1, 1)
        decision = clear(method, case, 13)
        truth = prices(cfg, float(t), 1, 1)
        stats = account(decision, case, truth)
        return dict(
            pairs=decision["pairs"],
            payments=decision["payments"],
            sales=int(stats[0]),
            losses=int(stats[6]),
        )

    return settle


def run_case(table, i, rule, positive, n, settle):
    nv = 4 * n // 5 - 3 * n // 5
    nt = n - 4 * n // 5
    width = len(table).bit_length() - 1
    scores = (weights(width, rule) @ table[:, 0]).tolist()
    chosen = winners(scores, positive)
    records = []
    for m in chosen:
        v, t = map(int, table[m])
        r = settle(F(v - int(table[0, 0]), nv), F(t - int(table[0, 1]), nt))
        records.append(
            dict(
                mask=m,
                receipts=[(j, 1) for j in range(width) if m >> j & 1],
                validation=v,
                test=t,
                **r,
            )
        )
    totals = dict(
        receipt=mean(F(((m >> i) & 1) + ((m >> 8) & 1)) for m in chosen),
        accuracy=mean(F(100 * r["test"], nt) for r in records),
        sales=mean(F(r["sales"]) for r in records),
        losses=mean(F(r["losses"]) for r in records),
        double=mean(F(((m >> i) & 1) * ((m >> 8) & 1)) for m in chosen),
    )
    return totals, dict(
        score_numerators=scores,
        denominator=nv * (2 ** (width - 1) if rule == "banzhaf" else factorial(width)),
        outcomes=records,
    )


def read(root):
    folder = root / "audit_v1"
    raw = (folder / "overlap_plan.json").read_bytes()
    if (
        hashlib.sha256(raw).hexdigest()
        != "e7c5e873cb26951a1724b84ee9f63fcc212158213a9cf19d52c3bae364040b58"
    ):
        raise ValueError("plan drift")
    plan = json.loads(raw)
    games = json.loads(gzip.decompress((folder / "overlap_games.json.gz").read_bytes()))
    sources = json.loads((folder / "uci_receipt.json").read_text())["included"]
    if len(sources) != 18 or set(games) != {f"{s}-{k}" for s in sources for k in plan["seeds"]}:
        raise ValueError("incomplete")
    for g in games.values():
        n = g["n"]
        if not 80 <= n <= plan["cap"] or set(g["partial"]) != {"0", "50", "90"}:
            raise ValueError("design")
        limits = [4 * n // 5 - 3 * n // 5, n - 4 * n // 5]
        for data, shape in [
            (g["base"], (256, 2)),
            (list(g["partial"].values()), (3, 8, 2, 128, 2)),
        ]:
            h = np.asarray(data)
            if h.shape != shape or h.dtype.kind not in "iu" or (h < 0).any() or (h > limits).any():
                raise ValueError("hit table")
    return plan, games


def summarize(groups):
    blocks = {}
    for name, by in groups.items():
        if len(by) != 18 or {len(x) for x in by.values()} != {24}:
            raise ValueError("unbalanced")
        blocks[name] = {
            src: {k: float(mean(r[k] for r in rows)) for k in rows[0]} for src, rows in by.items()
        }
    rng = np.random.default_rng(60913)
    indices = rng.integers(18, size=(20000, 18))

    def stats(x):
        x = np.asarray(x)
        return dict(
            effect=float(x.mean()),
            interval=np.quantile(x[indices].mean(axis=1), [0.025, 0.975]).tolist(),
        )

    means = {
        k: {m: stats([row[m] for row in by.values()]) for m in next(iter(by.values()))}
        for k, by in blocks.items()
    }
    a, b = [groups[name + "_50_fixed"] for name in ("banzhaf", "shapley")]
    diff = [sum(r["gain"] for r in a[s]) - sum(r["gain"] for r in b[s]) for s in a]
    w = sum(x > 0 for x in diff)
    n = sum(x != 0 for x in diff)
    primary = dict(
        **stats(np.array(diff) * 100 / 24),
        positive=w,
        negative=n - w,
        ties=18 - n,
        p=min(1, 2 * sum(comb(n, j) for j in range(min(w, n - w) + 1)) / 2**n),
    )
    return dict(primary=primary, summary=means, blocks=blocks)


def audit(root, trace=None):
    plan, games = read(root)
    cfg = json.loads((Path(__file__).resolve().parents[1] / "configs/linked_v1.json").read_text())
    settle = market(cfg)
    groups = defaultdict(lambda: defaultdict(list))
    for bank, game in games.items():
        src = bank.split("-")[0]
        for i in range(8):
            if trace and (bank, i) != trace[:2]:
                continue
            for q in plan["overlap_percent"]:
                if trace and q != trace[2]:
                    continue
                table = expand(game, i, q)
                for rule in ("banzhaf", "shapley"):
                    for mode in ("fixed", "positive"):
                        if trace and (rule, mode) != trace[3:]:
                            continue
                        args = (i, rule, mode == "positive", game["n"], settle)
                        before, left = run_case(np.asarray(game["base"]), *args)
                        after, right = run_case(table, *args)
                        delta = {k: after[k] - before[k] for k in after}
                        delta.update(
                            gain=int(delta["receipt"] > 0),
                            gain_with_more_losses=int(delta["receipt"] > 0 and delta["losses"] > 0),
                            gain_with_both=int(
                                delta["receipt"] > 0
                                and delta["losses"] > 0
                                and delta["accuracy"] < 0
                            ),
                            lost=int(delta["receipt"] < 0),
                            gain_with_test_drop=int(delta["receipt"] > 0 and delta["accuracy"] < 0),
                        )
                        if trace:
                            return dict(
                                game=bank,
                                owner=i,
                                added_id=8,
                                overlap=q,
                                rule=rule,
                                mode=mode,
                                baseline=left,
                                split=right,
                                change={k: float(v) for k, v in delta.items()},
                            )
                        groups[f"{rule}_{q}_{mode}"][src].append(delta)
    if trace:
        raise ValueError("unknown case")
    return summarize(groups)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--verify", action="store_true")
    mode.add_argument("--trace", nargs=5, metavar=("GAME", "OWNER", "PERCENT", "RULE", "MODE"))
    args = p.parse_args()
    if args.trace:
        k, i, q, r, m = args.trace
        print(json.dumps(audit(args.root, (k, int(i), int(q), r, m)), indent=2))
    else:
        out = audit(args.root)
        f = args.root / "audit_v1/overlap_results.json"
        trace = json.loads(json.dumps(audit(args.root, ("43-63102", 4, 50, "banzhaf", "fixed"))))
        example = f.with_name("overlap_trace.json")
        if args.verify:
            if json.loads(example.read_text()) != trace:
                raise ValueError("trace mismatch")
            if json.loads(f.read_text()) != out:
                raise ValueError("overlap mismatch")
        else:
            example.write_text(json.dumps(trace, indent=2) + "\n")
            f.write_text(json.dumps(out, indent=2) + "\n")
