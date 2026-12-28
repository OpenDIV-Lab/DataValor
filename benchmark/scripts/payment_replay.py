"""Run feature-only procurement adapters before looking up test outcomes."""

import json
import sys
from decimal import Decimal
from pathlib import Path
from statistics import mean

from datamechbench.runner import build_registry
from datamechbench.models import ProcurementInput, MarketOutcome, PaymentRecord
from datamechbench.market_contract import (
    validate_market_structure,
    payment_totals,
    procurement_payment_complete,
)
from datamechbench.feature_market_analysis import hierarchical_mean


def replay(study, output):
    registry = build_registry()
    methods = {
        n: registry.create(n)
        for n in ("marginal_utility_per_cost", "value_cost_greedy", "uniform_posted_offer")
    }
    methods.update(dict(rows_per_cost=None, lowest_ask=None, exact_coverage=None))
    games = {p.stem: json.loads(p.read_text()) for p in (study / "selection/games").glob("*.json")}
    rows = []
    for line in (study / "selection/plans.jsonl").read_text().splitlines():
        plan = json.loads(line)
        game = games[plan["bank_id"]]
        owners = tuple(game["owner_ids"])
        scores = game["feature_tables"][str(plan["width"])]

        def mask(ids, owners=owners):
            return sum(1 << owners.index(i) for i in ids)

        case = ProcurementInput(
            owners,
            dict(zip(owners, map(Decimal, plan["costs"]), strict=True)),
            Decimal(plan["budget"]),
            lambda ids, scores=scores, mask=mask: scores[mask(ids)],
            {o: scores[1 << j] for j, o in enumerate(owners)},
        )
        for name, method in methods.items():
            if method is not None:
                out = method.allocate(case, 0)
            else:
                if name == "exact_coverage":
                    selected = [o for j, o in enumerate(owners) if plan["feature_mask"] >> j & 1]
                else:
                    ranks = {
                        o: (
                            case.reported_costs[o]
                            if name == "lowest_ask"
                            else -Decimal(len(game["owner_rows"][o])) / case.reported_costs[o]
                        )
                        for o in owners
                    }
                    remaining = case.budget
                    selected = []
                    for o in sorted(owners, key=ranks.get):
                        if case.reported_costs[o] <= remaining:
                            selected.append(o)
                            remaining -= case.reported_costs[o]
                out = MarketOutcome(
                    selected_ids=tuple(selected),
                    payments=tuple(
                        PaymentRecord("buyer", o, case.reported_costs[o], "reported_cost", (o,))
                        for o in selected
                    ),
                )
            validate_market_structure(case, out)
            _, receipts = payment_totals(out)
            paid = sum(receipts.values(), Decimal(0))
            valid = (
                procurement_payment_complete(out, {"payments"})
                and paid <= case.budget
                and all(receipts[i] >= case.reported_costs[i] for i in out.selected_ids)
            )
            rows.append(
                dict(
                    **{
                        k: plan[k]
                        for k in (
                            "bank_id",
                            "case_id",
                            "dataset_family",
                            "platform",
                            "price_mode",
                            "partition",
                            "budget_ratio",
                            "model",
                        )
                    },
                    method=name,
                    mask=mask(out.selected_ids),
                    receipts={k: str(v) for k, v in receipts.items()},
                    valid=valid,
                    spent=float(paid / case.budget),
                    purchase=int(bool(out.selected_ids)),
                )
            )
    tests = {
        p.stem: json.loads(p.read_text())["test_utility"]
        for p in (study / "evaluation/games").glob("*.json")
    }
    with output.open("w") as f:
        for row in rows:
            row["accuracy"] = tests[row["bank_id"]][row["mask"]]
            print(json.dumps(row, sort_keys=True), file=f)
    results = {}
    for method in methods:
        group = [r for r in rows if r["method"] == method]
        results[method] = {
            k: mean(hierarchical_mean(group, k).values()) for k in ("accuracy", "purchase", "spent")
        }
        results[method].update(cases=len(group), valid=sum(r["valid"] for r in group))
        for regime in ("iid", "feature_cluster"):
            for ratio in (0.15, 0.35, 0.65):
                block = [
                    r
                    for r in group
                    if r["partition"] == regime and float(r["budget_ratio"]) == ratio
                ]
                results[method][f"{regime}-{ratio}"] = {
                    k: mean(hierarchical_mean(block, k).values())
                    for k in ("accuracy", "purchase", "spent")
                }
    return results


if __name__ == "__main__":
    print(json.dumps(replay(Path(sys.argv[1]), Path(sys.argv[2])), indent=2))
