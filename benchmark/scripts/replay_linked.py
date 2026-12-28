"""Recompute the cross-track and seller-scale results offline from frozen evidence."""

import argparse
import json
import shutil
from collections import Counter
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory

from core_purchases import METHODS
from license_audit import report
from linked_market import main, sha
from match_volume import compute
from six_scale import summarize
from volume_uncertainty import analyze


def verify_order(r, cache):
    n = r["n"]
    if (
        n not in (8, 16)
        or r["method"] not in METHODS
        or r["mode"] not in ("equal", "ranked")
        or r["shock"] not in ("uniform", "neighbor")
    ):
        raise ValueError("unexpected design")
    prob = {"cgl_randomized": 0.6, "jt_random_eom": 0.5}.get(r["method"], 0)
    if r["draw"] not in ((13, 71) if prob else (13,)):
        raise ValueError("invalid random branch")
    prices = list(map(Decimal, r["prices"]))
    if len(prices) != n or any(not v.is_finite() or v <= 0 for v in prices):
        raise ValueError("invalid asks")
    ids = {f"o{i}": i for i in range(n)}
    paid = {ids[o]: Decimal(v) for o, v in r["receipts"].items()}
    total = sum(paid.values(), Decimal(0))
    if any(not v.is_finite() or v < prices[j] for j, v in paid.items()) or total > sum(
        prices
    ) * Decimal("0.35"):
        raise ValueError("cash check")
    asks = sum((prices[j] for j in paid), Decimal(0))
    ranks = sorted(range(n), key=lambda i: (prices[i], i))

    def keep(j):
        ratio = Decimal(1) if r["mode"] == "equal" else 1 - Decimal(ranks.index(j)) / (10 * (n - 1))
        return Decimal("1.1") * ratio

    keys = r["dataset_family"], r["seed"], n
    expected = Counter()
    for a, b in combinations(range(n), 2):
        if r["shock"] == "neighbor" and abs(ranks.index(a) - ranks.index(b)) not in (1, n - 1):
            continue
        x = sum(1 << j for j, v in paid.items() if j not in (a, b) or v >= keep(j) * prices[j])
        y = sum(1 << j for j in paid if j not in (a, b) or total >= keep(j) * asks)
        expected[x, y] += 1
    observed = {}
    for a, b, m, x, y in r["counts"]:
        if (a, b) in observed:
            raise ValueError("duplicate outcome")
        observed[a, b] = m
        for mask, value in [(a, x), (b, y)]:
            if not 0 <= value <= 1 or cache.setdefault((*keys, mask), value) != value:
                raise ValueError("inconsistent score")
    if expected != observed:
        raise ValueError("delivery counts")
    gap = sum(m * (x - y) for a, b, m, x, y in r["counts"]) * 100 / sum(expected.values())
    switch = sum(m for a, b, m, x, y in r["counts"] if a != b) * 100 / sum(expected.values())
    if abs(gap - r["gap"]) > 1e-10 or abs(switch - r["switch"]) > 1e-10:
        raise ValueError("contrast mismatch")


def verify_six(root):
    rows = list(map(json.loads, (root / "six.jsonl").read_text().splitlines()))
    cache = {}
    if len(rows) != 19968:
        raise ValueError("incomplete seller panel")
    for r in rows:
        verify_order(r, cache)
    if summarize(rows) != json.loads((root / "six.json").read_text()):
        raise ValueError("bad aggregation")
    return len(rows)


def verify(root, config, fast=False):
    cfg = json.loads(config.read_text())
    if sha(config) != (root / "design.sha256").read_text().split()[0]:
        raise ValueError("configuration drift")
    print(verify_six(root), "seller scenarios verified", flush=True)
    main(config, root, "verify")
    if fast:
        return
    with TemporaryDirectory() as scratch:
        tmp = Path(scratch)
        shutil.copyfile(root / "validation.json", tmp / "validation.json")
        main(config, tmp, "plan")
        import gzip

        if gzip.decompress((tmp / "orders.jsonl.gz").read_bytes()) != gzip.decompress(
            (root / "orders.jsonl.gz").read_bytes()
        ):
            raise ValueError("orders changed")
    for name, func in [("pricing", report), ("volume", compute)]:
        result, df = func(cfg, root)
        if (
            json.loads(json.dumps(result)) != json.loads((root / (name + ".json")).read_text())
            or df.to_csv(index=False) != (root / (name + ".csv")).read_text()
        ):
            raise ValueError(name + " changed")
        if name == "volume" and analyze(cfg, df) != json.loads(
            (root / "uncertainty.json").read_text()
        ):
            raise ValueError("uncertainty changed")
        print(name, len(df), "comparisons verified", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "configs/linked_v1.json",
    )
    parser.add_argument("--fast", action="store_true")
    args = parser.parse_args()
    verify(args.root, args.config, args.fast)
