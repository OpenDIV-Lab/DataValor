"""Conditional permutation expectations for actual supplier recurrence."""

import argparse
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np


def compare(rows):
    n = len(rows)
    if n < 10:
        return None
    counts = Counter(s for _, s in rows)
    cross = [a == b for (t, a), (u, b) in zip(rows, rows[1:], strict=False) if t != u]
    if not cross:
        return None
    return dict(
        n=n,
        pairs=len(cross),
        matches=sum(cross),
        same_all=sum(a == b for (_, a), (_, b) in zip(rows, rows[1:], strict=False)),
        numerator=sum(k * (k - 1) for k in counts.values()),
    )


def extract(path, folder):
    target = json.loads((folder / "chilecompra-2024-source-receipt.json").read_text())
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != target["source_sha256"]:
            raise ValueError("award snapshot")
    from datamechbench.heldout_sources import (
        calibrate_procurement_costs,
        extract_chilecompra_award_amounts,
    )

    plan = json.loads((folder / "bridge_plan.json").read_text())
    costs = {d: [] for d in plan["dates"]}
    groups = defaultdict(list)
    seen = set()
    with gzip.open(path) as f:
        for line in f:
            x = json.loads(line)
            day = str(x.get("date", ""))[:10]
            if day in plan["pilot_exclusions"]:
                continue
            if day in costs:
                costs[day].extend(extract_chilecompra_award_amounts([x], cohort_date=day))
            if len(x.get("awards", [])) != 1:
                continue
            a = x["awards"][0]
            v = a.get("value") or {}
            t = a.get("date") or ""
            buyer = (x.get("buyer") or {}).get("id")
            key = x.get("ocid")
            suppliers = a.get("suppliers") or []
            if not (
                buyer
                and key
                and len(suppliers) == 1
                and suppliers[0].get("id")
                and t.startswith("2024-")
                and t.endswith("Z")
                and t[:10] not in plan["pilot_exclusions"]
                and a.get("status") == "active"
                and v.get("currency") == "CLP"
                and (v.get("amount") or 0) > 0
            ):
                continue
            if key in seen:
                continue
            seen.add(key)
            groups[buyer, t[:7]].append((t, key, suppliers[0]["id"]))
    out = defaultdict(list)
    for (buyer, month), records in sorted(groups.items()):
        rows = [(t[:10], s) for t, _, s in sorted(records)]
        x = compare(rows)
        if x is None:
            continue
        top = Counter(s for _, s in rows).most_common(1)[0][0]
        out[buyer].append(
            dict(month=month, base=x, reduced=compare([(t, s) for t, s in rows if s != top]))
        )
    return dict(
        eligible=len(seen),
        blocks=list(out.values()),
        costs={
            k: dict(n=len(v), values=list(map(str, calibrate_procurement_costs(v).values())))
            for k, v in costs.items()
        },
    )


def analyze(data):
    def summary(variant):
        buyers = []
        markets = awards = pairs = 0
        for months in data["blocks"]:
            diffs = []
            for r in months:
                x = r["reduced" if variant == "reduced" else "base"]
                if x is None or (variant == "dec" and r["month"] != "2024-12"):
                    continue
                n = x["n"]
                hits, k = (x["same_all"], n - 1) if variant == "all" else (x["matches"], x["pairs"])
                markets += 1
                awards += n
                pairs += k
                diffs.append((hits / k, x["numerator"] / (n * (n - 1))))
            if diffs:
                buyers.append(np.mean(diffs, axis=0))
        a, b = np.array(buyers).T * 100
        d = a - b
        rng = np.random.default_rng(7405)
        draws = np.concatenate([rng.choice(d, (200, len(d))).mean(axis=1) for _ in range(100)])
        return dict(
            buyers=len(d),
            markets=markets,
            awards=awards,
            pairs=pairs,
            same=float(a.mean()),
            permuted=float(b.mean()),
            gap=float(d.mean()),
            interval=np.quantile(draws, [0.025, 0.975]).tolist(),
            positive=int((d > 0).sum()),
        )

    return {n: summary(n) for n in ["base", "all", "reduced", "dec"]}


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

    file = folder / "award_counts.json"
    if args.raw:
        save(file, extract(args.raw, folder))
    save(folder / "award_results.json", analyze(json.loads(file.read_text())))
