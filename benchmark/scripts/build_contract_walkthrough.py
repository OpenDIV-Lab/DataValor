#!/usr/bin/env python3
"""Executable paper example: auditable, incomplete, and over-budget outcomes."""

import json
from decimal import Decimal as D
from pathlib import Path

from datamechbench.metrics import evaluate_procurement_metrics
from datamechbench.models import (
    AllocationRecord,
    MarketOutcome,
    MethodSpec,
    PaymentRecord,
    ProcurementCase,
    ProcurementInput,
)
from datamechbench.registry import validate_output
from datamechbench.resource_artifacts import seal_artifacts

root = Path(__file__).resolve().parents[1]
out = root / "outputs/contract_walkthrough_v1"
out.mkdir(exist_ok=True)
p = ProcurementInput(
    ("A", "B"),
    {"A": D(4), "B": D(3)},
    D(6),
    lambda owners: float(8 * ("A" in owners) + 6 * ("B" in owners)),
)
c = ProcurementCase("paper-running-case", p, p.reported_costs, "additive")
spec = MethodSpec(
    "paper-audit-fixture",
    "procurement",
    "baseline",
    "explicit illustrative outcomes",
    "1",
    capabilities=frozenset({"payments", "truthful_payments"}),
)
scenarios = {
    "auditable_split": (("A",), (("A", "2"), ("A", "2"))),
    "missing_receipt": (("A", "B"), (("A", "4"),)),
    "over_budget": (("A", "B"), (("A", "4"), ("B", "3"))),
    "explicit_zero": (("A", "B"), (("A", "4"), ("B", "0"))),
}
records = {}
for name, (owners, fees) in scenarios.items():
    outcome = MarketOutcome(
        owners,
        tuple(AllocationRecord(o, "buyer", (o,)) for o in owners),
        tuple(PaymentRecord("buyer", o, D(fee), "illustration") for o, fee in fees),
    )
    validate_output(spec, p, outcome)
    m = evaluate_procurement_metrics(c, outcome, spec)
    status = (
        "abstain"
        if not m["budget_violation"].applicable or not m["seller_ir_violation_count"].applicable
        else "fail"
        if m["budget_violation"].value or m["seller_ir_violation_count"].value
        else "cash_checks_pass"
    )
    records[name] = dict(
        selected=owners,
        receipts=fees,
        status=status,
        utility=p.utility(owners),
        metrics={
            k: m[k].to_dict()
            for k in ["total_payment", "budget_violation", "seller_ir_violation_count"]
        },
    )
assert records["auditable_split"]["status"] == "cash_checks_pass"
assert records["missing_receipt"]["status"] == "abstain"
assert records["over_budget"]["status"] == "fail"
assert records["explicit_zero"]["metrics"]["seller_ir_violation_count"]["value"] == 1
(out / "summary.json").write_text(
    json.dumps(
        dict(
            case=dict(budget=6, cost_A=4, cost_B=3, utility_A=8, utility_B=6),
            scenarios=records,
            scope="An executable illustration, not measured market evidence, a DSIC test, or full source-admission qualification.",
        ),
        indent=2,
    )
    + "\n"
)
seal_artifacts(out, [Path(__file__)])
print(json.dumps({k: v["status"] for k, v in records.items()}))
