#!/usr/bin/env python3
"""Check source rule branches and payments using an independent rational oracle."""

import argparse
import json
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import numpy as np
from datamechbench.models import ProcurementInput
from datamechbench.procurement_reference import allocation, critical_payment
from datamechbench.resource_artifacts import seal_artifacts
from datamechbench.runner import build_registry

root = Path(__file__).resolve().parents[1]
p = argparse.ArgumentParser()
p.add_argument("--output", type=Path, default=root / "outputs/paper_procurement_reference_v1")
a = p.parse_args()
a.output.mkdir(parents=True, exist_ok=True)
registry = build_registry()
methods = [
    "generalized_proportional_share",
    "cgl_deterministic",
    "cgl_randomized",
    "jt_greedy_tm",
    "jt_random_eom",
    "jt_deterministic_eom",
]
fixtures = []
for kind in ["additive", "coverage"]:
    for n in [3, 5, 6]:
        for seed in [23, 41, 59, 83]:
            rng = np.random.default_rng(seed + n)
            costs = [Fraction(int(x), 10) for x in rng.integers(1, 15, size=n)]
            budget = Fraction(2 * n, 5)
            weights = rng.integers(1, 12, size=n)
            coverage = rng.random((n, 9)) > 0.5
            values = []
            for mask in range(1 << n):
                ids = [i for i in range(n) if mask >> i & 1]
                value = (
                    sum(int(weights[i]) for i in ids)
                    if kind == "additive"
                    else int(np.any(coverage[ids], axis=0).sum())
                    if ids
                    else 0
                )
                values.append(Fraction(value))
            fixtures.append(
                dict(
                    id=f"{kind}-n{n}-s{seed}", kind=kind, costs=costs, budget=budget, values=values
                )
            )
# Separate positive-domain boundary from the nonnegative-cost edge; never drop a mismatch.
fixtures.append(
    dict(
        id="zero-cost-positive-item",
        kind="zero_cost_boundary",
        costs=[Fraction(0), Fraction(1), Fraction(2)],
        budget=Fraction(2),
        values=[
            Fraction(sum([5, 3, 1][i] for i in range(3) if mask >> i & 1)) for mask in range(8)
        ],
    )
)
rows = []
for f in fixtures:
    n = len(f["costs"])
    owners = tuple(f"o{i}" for i in range(n))
    public = ProcurementInput(
        owners,
        {
            o: Decimal(f["costs"][i].numerator) / Decimal(f["costs"][i].denominator)
            for i, o in enumerate(owners)
        },
        Decimal(f["budget"].numerator) / Decimal(f["budget"].denominator),
        lambda ids: float(f["values"][sum(1 << owners.index(o) for o in set(ids))]),
        {o: float(f["values"][1 << i]) for i, o in enumerate(owners)},
    )
    for method in methods:
        spec = registry.create(method).spec
        for seed in [0, 1, 2, 3] if spec.stochastic else [0]:
            expected = allocation(method, tuple(f["costs"]), f["budget"], f["values"], seed)
            native = registry.create(method).allocate(public, seed)
            actual = tuple(owners.index(o) for o in native.selected_ids)
            payments = {owners.index(p.payee_id): float(p.amount) for p in native.payments}
            reference = {
                i: float(
                    critical_payment(method, i, tuple(f["costs"]), f["budget"], f["values"], seed)
                )
                for i in expected
            }
            maximum = max(
                [abs(reference[i] - payments[i]) for i in set(reference) & set(payments)] or [0.0]
            )
            rows.append(
                dict(
                    fixture_id=f["id"],
                    kind=f["kind"],
                    method_id=method,
                    seed=seed,
                    selected_agree=actual == expected,
                    payments_agree=set(reference) == set(payments) and maximum <= 1e-7,
                    native_selected=actual,
                    reference_selected=expected,
                    native_payments=payments,
                    reference_payments=reference,
                    maximum_payment_difference=maximum,
                )
            )
summary = dict(
    fixture_count=len(fixtures),
    comparison_count=len(rows),
    allocation_mismatches=sum(not r["selected_agree"] for r in rows),
    payment_mismatches=sum(not r["payments_agree"] for r in rows),
    method_count=6,
    externally_authored_reference=False,
    scope="Independently derived rational source-rule evaluation and algebraic critical-price partitions, not another author implementation. CGL/JT source specializations and branch probabilities are explicit. Positive and zero-cost domains are both retained. Finite fixtures do not prove general correctness.",
)
(a.output / "comparisons.json").write_text(json.dumps(rows, sort_keys=True, indent=2) + "\n")
(a.output / "summary.json").write_text(json.dumps(summary, sort_keys=True, indent=2) + "\n")
(a.output / "fixtures.json").write_text(
    json.dumps(
        [
            {k: ([str(x) for x in v] if isinstance(v, list) else str(v)) for k, v in f.items()}
            for f in fixtures
        ],
        indent=2,
    )
    + "\n"
)
seal_artifacts(
    a.output,
    [
        Path(__file__),
        root / "src/datamechbench/procurement_reference.py",
        root / "src/datamechbench/methods/procurement_truthful.py",
    ],
)
print(json.dumps(summary, indent=2))
