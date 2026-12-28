"""Finite SBBA diagnostics distinguish random couplings from expected payoffs.

The original implementation is unchanged. Every exact-support outcome is
obtained from that implementation; probability 1/k follows its uniform seller
exclusion primitive. Participant-priority is a separately declared coupling.
"""

from __future__ import annotations

import itertools
import json
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from .finite_incentives import _trading_utility
from .methods.trading_double import _ranked, _sbba
from .models import TradeInput


@lru_cache(maxsize=None)
def sbba_support(bids, asks):
    case = TradeInput("coupling-diagnostic", ("b0", "b1"), ("s0", "s1"), dict(bids), dict(asks))
    buyers, sellers, count = _ranked(case)
    sample = _sbba(case, 0)
    if sample.diagnostics.get("branch") != "seller_lottery_trade_reduction":
        return (sample,)
    found = {}
    for seed in range(10000):
        output = _sbba(case, seed)
        found[output.diagnostics["excluded_seller"]] = output
        if len(found) == count:
            return tuple(found[s] for s in sellers[:count])
    raise ValueError("Exact uniform exclusion support not fully recovered")


def support_for(case):
    return sbba_support(tuple(sorted(case.bids.items())), tuple(sorted(case.asks.items())))


def priority_outcome(case, priority):
    support = support_for(case)
    if len(support) == 1:
        return support[0]
    eligible = {o.diagnostics["excluded_seller"]: o for o in support}
    return next(eligible[s] for s in priority if s in eligible)


def expected_utility(case, actor, true_type):
    outcomes = support_for(case)
    return sum(
        (_trading_utility(o, actor, true_type, buyer=actor in case.bids) for o in outcomes),
        Decimal(0),
    ) / Decimal(len(outcomes))


def run_coupling_audit(output: Path):
    output.mkdir(parents=True, exist_ok=True)
    types = tuple(map(Decimal, ["1", "2", "3", "4"]))
    reports = tuple(map(Decimal, ["0", "1", "2", "3", "4", "5"]))
    actors = ("b0", "b1", "s0", "s1")
    tol = Decimal("1e-9")
    results = {
        name: dict(
            comparison_count=0,
            witness_count=0,
            tie_free_witness_count=0,
            maximum_gain="0",
            first_witness=None,
        )
        for name in ["native_fixed_seed", "participant_priority", "exact_expected_payoff"]
    }

    def record(name, profile, actor, report, gain, randomness):
        r = results[name]
        r["comparison_count"] += 1
        if gain > tol:
            r["witness_count"] += 1
            r["tie_free_witness_count"] += len(set(profile.values())) == len(profile)
            r["maximum_gain"] = str(max(Decimal(r["maximum_gain"]), gain))
            if r["first_witness"] is None:
                r["first_witness"] = dict(
                    true_types={k: str(v) for k, v in profile.items()},
                    actor=actor,
                    report=str(report),
                    gain=str(gain),
                    randomness=randomness,
                )

    for values in itertools.product(types, repeat=4):
        profile = dict(zip(actors, values, strict=True))
        case = TradeInput(
            "coupling-diagnostic",
            actors[:2],
            actors[2:],
            {a: profile[a] for a in actors[:2]},
            {a: profile[a] for a in actors[2:]},
        )
        for actor in actors:
            buyer = actor in case.bids
            for report in reports:
                if report == profile[actor]:
                    continue
                deviation = TradeInput(
                    case.product_id,
                    case.buyer_ids,
                    case.seller_ids,
                    {**case.bids, **({actor: report} if buyer else {})},
                    {**case.asks, **({actor: report} if not buyer else {})},
                )
                for seed in range(4):
                    gain = _trading_utility(
                        _sbba(deviation, seed), actor, profile[actor], buyer=buyer
                    ) - _trading_utility(_sbba(case, seed), actor, profile[actor], buyer=buyer)
                    record("native_fixed_seed", profile, actor, report, gain, dict(seed=seed))
                for priority in itertools.permutations(case.seller_ids):
                    gain = _trading_utility(
                        priority_outcome(deviation, priority), actor, profile[actor], buyer=buyer
                    ) - _trading_utility(
                        priority_outcome(case, priority), actor, profile[actor], buyer=buyer
                    )
                    record(
                        "participant_priority",
                        profile,
                        actor,
                        report,
                        gain,
                        dict(priority=priority),
                    )
                record(
                    "exact_expected_payoff",
                    profile,
                    actor,
                    report,
                    expected_utility(deviation, actor, profile[actor])
                    - expected_utility(case, actor, profile[actor]),
                    dict(uniform_exclusion_support="complete"),
                )
    summary = dict(
        method="sbba",
        profile_count=256,
        true_types=list(map(str, types)),
        reports=list(map(str, reports)),
        views=results,
        scope="Finite 2-buyer/2-seller unilateral report domain. Exact expectations enumerate the source uniform exclusion support, not random seeds. Native implementation is unchanged; identity-priority is a coupling diagnostic with the same one-report distribution. Neither no-witness result is a general theorem.",
        qualification_policy="Fixed-seed coupling is an optional implementation-stability requirement, not a default expected-incentive or economic-feasibility gate.",
    )
    (output / "summary.json").write_text(json.dumps(summary, sort_keys=True, indent=2) + "\n")
    return summary
