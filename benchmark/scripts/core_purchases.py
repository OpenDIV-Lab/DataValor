"""Execute six core procurement adapters on the same buyer-visible panel."""

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
from pathlib import Path
from statistics import mean

from datamechbench.feature_market_analysis import hierarchical_mean
from datamechbench.market_contract import payment_totals, procurement_payment_complete
from datamechbench.models import ProcurementInput
from datamechbench.registry import validate_output
from datamechbench.runner import build_registry

METHODS = [
    "generalized_proportional_share",
    "cgl_deterministic",
    "cgl_randomized",
    "jt_greedy_tm",
    "jt_deterministic_eom",
    "jt_random_eom",
]


def design_mean(rows, metric):
    """Integrate the two deterministic branches before averaging markets."""
    from collections import defaultdict

    from numpy.random import default_rng

    probability = {"cgl_randomized": 0.6, "jt_random_eom": 0.5}.get(rows[0].get("method"))
    if probability is None:
        return hierarchical_mean(rows, metric)
    draws = {seed: default_rng(seed).random() for seed in (13, 37, 71)}
    cases = defaultdict(dict)
    for row in rows:
        if row["method"] != rows[0]["method"]:
            raise ValueError("mixed methods")
        key = (row["case"], row.get("predictor"))
        branch = draws[row["seed"]] < probability
        if branch in cases[key] and cases[key][branch] != row[metric]:
            raise ValueError("nonconstant branch outcome")
        cases[key][branch] = row[metric]
    averaged = []
    for row in rows:
        vals = cases.pop((row["case"], row.get("predictor")), None)
        if vals is None:
            continue
        if len(vals) != 2:
            raise ValueError("missing randomized branch")
        averaged.append(
            dict(row, expectation=probability * vals[True] + (1 - probability) * vals[False])
        )
    return hierarchical_mean(averaged, "expectation")


def run(job):
    base, bank, plans = job
    g = json.loads((base / "selection/games" / (bank + ".json")).read_text())
    owners = tuple(g["owner_ids"])
    registry = build_registry()
    records = []

    def mask(ids):
        return sum(1 << owners.index(i) for i in ids)

    for p in plans:
        f = g["feature_tables"][str(p["width"])]
        c = ProcurementInput(
            owners,
            dict(zip(owners, map(Decimal, p["costs"]), strict=True)),
            Decimal(p["budget"]),
            lambda ids, f=f: f[mask(ids)],
            {o: f[1 << j] for j, o in enumerate(owners)},
            metadata={"utility_information": "unlabeled_public_feature_facility_location"},
        )
        for name in METHODS:
            method = registry.create(name)
            for seed in [13, 37, 71] if method.spec.stochastic else [13]:
                out = method.allocate(c, seed)
                validate_output(method.spec, c, out)
                _, paid = payment_totals(out)
                complete = procurement_payment_complete(out, method.spec.capabilities)
                spent = sum(paid.values(), Decimal(0))
                ir = complete and all(paid[o] >= c.reported_costs[o] for o in out.selected_ids)
                records.append(
                    dict(
                        case=p["case_id"],
                        bank=bank,
                        method=name,
                        seed=seed,
                        dataset_family=p["dataset_family"],
                        platform=p["platform"],
                        price_mode=p["price_mode"],
                        mask=mask(out.selected_ids),
                        sellers=len(out.selected_ids),
                        receipts={k: str(v) for k, v in paid.items()},
                        complete=complete,
                        spend=float(spent / c.budget) if complete else None,
                        within=spent <= c.budget if complete else None,
                        participation=ir if complete else None,
                        qualified=bool(ir and spent <= c.budget),
                    )
                )
    return records


def generate_receipts(study, out, ratio=0.15):
    jobs = {}
    for line in (study / "selection/plans.jsonl").read_text().splitlines():
        r = json.loads(line)
        if (
            r["partition"] == "feature_cluster"
            and r["model"] == "forest"
            and float(r["budget_ratio"]) == ratio
        ):
            jobs.setdefault(r["bank_id"], []).append(r)
    with ProcessPoolExecutor(max_workers=12) as pool, out.open("w") as stream:
        for rows in pool.map(run, [(study, k, v) for k, v in jobs.items()]):
            for row in rows:
                print(json.dumps(row, sort_keys=True), file=stream)


def main(study, out, ratio=0.15):
    generate_receipts(study, out, ratio)
    return summarize(study, out)


def summarize(study, out):
    tests = {
        p.stem: json.loads(p.read_text())["test_utility"]
        for p in (study / "evaluation/games").glob("*.json")
    }
    data = []
    for line in out.read_text().splitlines():
        r = json.loads(line)
        r["accuracy"] = 100 * mean(
            tests[r["bank"].replace("--forest", "--" + model)][r["mask"]]
            for model in ("forest", "logistic")
        )
        r["purchase"] = int(r["sellers"] > 0)
        data.append(r)
    results = {}
    for name in METHODS:
        block = [r for r in data if r["method"] == name]
        result = {
            k: mean(design_mean(block, k).values())
            if any(r[k] is not None for r in block)
            else None
            for k in ("accuracy", "sellers", "complete", "spend", "qualified", "purchase")
        }
        result.update(
            rows=len(block),
            missing=sum(not r["complete"] for r in block),
            fail=sum(r["complete"] and not r["qualified"] for r in block),
        )
        results[name] = result
    return results


if __name__ == "__main__":
    print(
        json.dumps(
            main(
                Path(sys.argv[1]),
                Path(sys.argv[2]),
                float(sys.argv[3]) if len(sys.argv) > 3 else 0.15,
            ),
            indent=2,
        )
    )
