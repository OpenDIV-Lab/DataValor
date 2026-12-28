"""Measure the extra posted cost of a second named supplier in actual offer groups."""

import argparse
import csv
import hashlib
import json
from collections import defaultdict
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from statistics import median


def extract(raw, folder):
    digest = json.loads((folder / "dadada_source_receipt.json").read_text())["data_sha256"]
    if hashlib.sha256(raw.read_bytes()).hexdigest() != digest:
        raise ValueError("listing snapshot")
    providers = {}
    groups = {}
    urls = set()
    out = []
    with raw.open(newline="") as f:
        for row in csv.DictReader(f):
            if row["platform"] != "Datarade" or row["price_mode"] != "one-off":
                continue
            price = Decimal(row["price"])
            provider = row["provider"].strip().casefold()
            category = row["category"].strip()
            area = row["coverage"].strip()
            if (
                price <= 0
                or not price.is_finite()
                or not all((provider, category, area, row["url"]))
                or row["url"] in urls
            ):
                raise ValueError("bad listing")
            urls.add(row["url"])
            out.append(
                dict(
                    group=groups.setdefault((category, area), len(groups)),
                    single="," not in area,
                    provider=providers.setdefault(provider, len(providers)),
                    price=str(price),
                    volume=row["volume"] or "0",
                )
            )
    return out


def cost(rows, volume=False):
    all_costs = []
    for a, b in combinations(rows, 2):
        if volume:
            x, y = Decimal(a["volume"]), Decimal(b["volume"])
            if min(x, y) <= 0 or max(x, y) > 2 * min(x, y):
                continue
        all_costs.append(
            (Decimal(a["price"]) + Decimal(b["price"]), a["provider"] != b["provider"])
        )
    if not all_costs:
        return None
    cheap = min(p for p, _ in all_costs)
    good = min((p for p, different in all_costs if different), default=None)
    return dict(
        minimum=str(cheap),
        diverse=None if good is None else str(good),
        ambiguous=good == cheap and (cheap, False) in all_costs,
        forced_same=good != cheap,
    )


def analyze(rows, mode):
    groups = defaultdict(list)
    ids = set()
    for r in rows:
        if mode == "single" and not r["single"]:
            continue
        ids.add(r["provider"])
        groups[r["group"]].append(r)
    details = {str(k): c for k, v in groups.items() if (c := cost(v, mode == "volume"))}
    ratios = [
        Decimal(c["diverse"]) / Decimal(c["minimum"])
        for c in details.values()
        if c["diverse"] is not None
    ]
    premiums = [float(x - 1) for x in ratios if x > 1]
    return dict(
        listings=sum(map(len, groups.values())),
        providers=len(ids),
        groups=len(groups),
        eligible=len(details),
        forced=sum(r["forced_same"] for r in details.values()),
        ties=sum(r["ambiguous"] for r in details.values()),
        no_alternative=len(details) - len(ratios),
        premium=len(premiums),
        median_premium=median(premiums) if premiums else None,
        within_10=sum(r <= Decimal("1.1") for r in ratios),
        within_50=sum(r <= Decimal("1.5") for r in ratios),
        rows=details,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--raw", type=Path)
    p.add_argument("--verify", action="store_true")
    args = p.parse_args()
    folder = args.root / "audit_v1"

    def save(f, x):
        if args.verify:
            if json.loads(f.read_text()) != x:
                raise ValueError(f.name)
        else:
            f.write_text(json.dumps(x, indent=2) + "\n")

    file = folder / "supply_rows.json"
    if args.raw:
        save(file, extract(args.raw, folder))
    rows = json.loads(file.read_text())
    if len(rows) != 695:
        raise ValueError("incomplete")
    save(folder / "supply_results.json", {m: analyze(rows, m) for m in ("single", "all", "volume")})
