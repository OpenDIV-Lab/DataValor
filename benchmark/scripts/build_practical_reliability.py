#!/usr/bin/env python3
"""Separate practical-method source-block stability from oracle sanity checks."""

import hashlib
import json
from collections import defaultdict
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

from datamechbench.historical_replay import load_cases
from datamechbench.metrology import analyze_block_reliability
from datamechbench.outcomes import parse_outcome
from datamechbench.report import load_jsonl_results

root = Path(__file__).resolve().parents[1]
output = root / "outputs/practical_reliability_v1"
output.mkdir(exist_ok=True)
rows = []
case_map = {}
inputs = []
for wave in ["kdd_heldout_confirmatory", "kdd_heldout_replication_v2"]:
    p = root / "outputs" / wave / "raw_results.jsonl"
    rows.extend(load_jsonl_results(p))
    inputs.append(
        dict(path=str(p.relative_to(root)), sha256=hashlib.sha256(p.read_bytes()).hexdigest())
    )
    for track, cases in load_cases(p.parent / "case_snapshot").items():
        case_map.update({(track, c.case_id): c for c in cases})


def qualified(row):
    if row.status != "completed" or not row.outcome:
        return False
    if row.track == "valuation":
        return True
    case = case_map[(row.track, row.case_id)]
    o = parse_outcome(row.track, row.outcome)
    if row.track == "procurement":
        paid = defaultdict(lambda: Decimal(0))
        for p in o.payments:
            if p.payee_id in case.true_costs:
                paid[p.payee_id] += p.amount
        return (
            set(paid) == set(o.selected_ids)
            and sum(paid.values(), Decimal(0)) <= case.public.budget
            and all(paid[s] >= case.true_costs[s] for s in o.selected_ids)
        )
    buyer_pay = defaultdict(lambda: Decimal(0))
    seller_pay = defaultdict(lambda: Decimal(0))
    for p in o.payments:
        if p.payer_id in case.true_values:
            buyer_pay[p.payer_id] += p.amount
        if p.payee_id in case.true_costs:
            seller_pay[p.payee_id] += p.amount
    # Economic feasibility uses frozen participant types and actual quantity records.
    buyer_q = defaultdict(lambda: Decimal(0))
    seller_q = defaultdict(lambda: Decimal(0))
    for a in o.allocations:
        if a.actor_id in case.true_values:
            buyer_q[a.actor_id] += a.quantity
        if a.counterparty_id in case.true_costs:
            seller_q[a.counterparty_id] += a.quantity
    return (
        set(buyer_q) == set(buyer_pay)
        and set(seller_q) == set(seller_pay)
        and all(case.true_values[b] * q >= buyer_pay[b] for b, q in buyer_q.items())
        and all(seller_pay[s] >= case.true_costs[s] * q for s, q in seller_q.items())
        and sum(buyer_pay.values(), Decimal(0)) >= sum(seller_pay.values(), Decimal(0))
    )


groups = defaultdict(list)
for row in rows:
    if row.metadata.get("method_role") != "oracle":
        groups[(row.track, row.method_id)].append(row)
eligible = {k for k, bank in groups.items() if all(qualified(r) for r in bank)}
views = {
    "historical_oracle_inclusive_sanity": asdict(
        analyze_block_reliability(rows, include_oracles=True)
    ),
    "complete_nonoracle_methods": asdict(analyze_block_reliability(rows)),
    "all_case_economically_qualified_nonoracle": asdict(
        analyze_block_reliability([r for r in rows if (r.track, r.method_id) in eligible])
    ),
}
summary = dict(
    views=views,
    eligible_methods={
        t: sorted(m for track, m in eligible if track == t)
        for t in ["valuation", "procurement", "trading"]
    },
    excluded_methods={
        t: sorted(m for track, m in groups if track == t and (track, m) not in eligible)
        for t in ["valuation", "procurement", "trading"]
    },
    inputs=inputs,
    qualification="Whole-method retention only if every recorded case/seed completes and meets actual hard budget/seller IR for procurement, buyer+seller IR and WBB for trading. No fixed-seed strategic gate; SBB is optional, not part of this view.",
    inference_scope="Descriptive five-block subsets per track; completeness and qualified pool are explicit. No population probability, independent seed count, or demonstrated transfer benefit.",
)
(output / "summary.json").write_text(json.dumps(summary, sort_keys=True, indent=2) + "\n")
print(
    json.dumps(
        {
            v: {
                t: dict(
                    winners=x["full_winner_ids"], leave_one_out=x["leave_one_out_exact_winner_rate"]
                )
                for t, x in r["tracks"].items()
            }
            for v, r in views.items()
        },
        indent=2,
    )
)
