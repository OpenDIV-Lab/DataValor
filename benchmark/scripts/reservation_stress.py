"""Enumerate one seller with a 10% cost shock after bids, holding offers fixed."""

import json
import sys
from decimal import Decimal
from pathlib import Path
from statistics import mean
from collections import defaultdict
from datamechbench.feature_market_analysis import hierarchical_mean


def stress(study, receipts):
    games = {
        p.stem: json.loads(p.read_text())["owner_ids"]
        for p in (study / "selection/games").glob("*.json")
    }
    tests = {
        p.stem: json.loads(p.read_text())["test_utility"]
        for p in (study / "evaluation/games").glob("*.json")
    }
    plans = {
        p["case_id"]: p
        for line in (study / "selection/plans.jsonl").read_text().splitlines()
        for p in [json.loads(line)]
    }
    grouped = defaultdict(list)
    with receipts.open() as stream:
        for line in stream:
            r = json.loads(line)
            p = plans[r["case_id"]]
            bank = p["bank_id"]
            owners = games[bank]
            affected = []
            if not r["valid"] or len(owners) != 8:
                raise ValueError("invalid original purchase")
            for j, o in enumerate(owners):
                if r["mask"] >> j & 1 and Decimal(r["receipts"][o]) < Decimal(
                    p["costs"][j]
                ) * Decimal("1.10"):
                    affected.append(r["mask"] ^ (1 << j))
            final = affected + [r["mask"]] * (8 - len(affected))
            r.update(
                refusal=len(affected) / 8,
                retained=mean(tests[bank][i] for i in final),
                empty=final.count(0) / 8,
            )
            grouped[r["method"]].append(r)
            if r["method"] == "exact_coverage":
                spend = sum(map(Decimal, r["receipts"].values()), Decimal(0))
                budget = Decimal(p["budget"])
                for rate in ("1.05", "1.10", "1.20"):
                    promised = min(spend * Decimal("1.10"), budget)
                    # Same multiplicative uplift for every winner, capped by slack.
                    protected = spend * Decimal(rate) <= promised
                    grouped["slack_" + rate].append(
                        dict(
                            r,
                            refusal=0 if protected else r["refusal"],
                            retained=r["accuracy"] if protected else r["retained"],
                            empty=float(not r["mask"]) if protected else r["empty"],
                            promised=float(promised / budget),
                        )
                    )
    result = {}
    for name, rows in grouped.items():
        for key, block in [
            ("all", rows),
            (
                "tight",
                [
                    r
                    for r in rows
                    if r["partition"] == "feature_cluster" and float(r["budget_ratio"]) == 0.15
                ],
            ),
        ]:
            result[name + "-" + key] = {
                k: 100 * mean(hierarchical_mean(block, k).values())
                for k in ("accuracy", "refusal", "retained", "empty")
            }
            if name.startswith("slack_"):
                result[name + "-" + key]["promised"] = 100 * mean(
                    hierarchical_mean(block, "promised").values()
                )
    return result


if __name__ == "__main__":
    print(json.dumps(stress(Path(sys.argv[1]), Path(sys.argv[2])), indent=2))
