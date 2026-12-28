"""Complete SMQ count specialization and contract-separated privacy procurement.

Uses the published personalized exponential count release after procurement.
Synthetic public benchmark seeds/evaluator truth are not a deployed private
interface. The matched panel fixes epsilon ceilings at one, so fixed-contract
SMQ costs and the other methods' per-epsilon costs share the same units.
"""

from __future__ import annotations

import csv
import json
import math
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

import numpy as np

from .methods.privacy_procurement import _outcome
from .models import ProcurementInput
from .outcomes import serialize_outcome
from .resource_artifacts import seal_artifacts
from .runner import build_registry


def public_count_release(outcome):
    """Allowlisted data-bit release under public, data-independent cost inputs.

    Evaluation truth, exact PMFs, private bits and reproducibility seeds are
    deliberately absent. This view does not claim privacy for cost reports.
    """
    return dict(
        estimate=float(outcome.diagnostics["private_query_estimate"]),
        selected_ids=list(outcome.selected_ids),
        payments=[
            dict(payer=p.payer_id, payee=p.payee_id, amount=str(p.amount)) for p in outcome.payments
        ],
        privacy_epsilon=outcome.diagnostics.get("privacy_epsilon"),
        privacy_epsilons=outcome.diagnostics.get("privacy_epsilons"),
    )


def pe_count_probabilities(bits, epsilons):
    """Published PE score: minimum weighted bit-flip cost to each count.

    For a lower count flip the cheapest one-bits; for a higher count flip the
    cheapest zero-bits. This is a functional specialization of the existing
    exponential mechanism, not a new privacy algorithm.
    """
    raw_bits = np.asarray(bits)
    epsilon = np.asarray(epsilons, dtype=float)
    if (
        raw_bits.shape != epsilon.shape
        or raw_bits.ndim != 1
        or not np.isin(raw_bits, [0, 1]).all()
        or not np.isfinite(epsilon).all()
        or (epsilon < 0).any()
    ):
        raise ValueError("binary bits and matching finite nonnegative epsilons required")
    bits = raw_bits.astype(int)
    count = int(bits.sum())
    n = len(bits)
    remove = np.r_[0.0, np.cumsum(np.sort(epsilon[bits == 1]))]
    add = np.r_[0.0, np.cumsum(np.sort(epsilon[bits == 0]))]
    scores = np.array([-remove[count - r] if r < count else -add[r - count] for r in range(n + 1)])
    weights = np.exp(scores / 2)
    return weights / weights.sum()


def smq_count(case: ProcurementInput, seed: int):
    owners = case.seller_ids
    n = len(owners)
    requirements = case.metadata["privacy_requirements"]
    eps = np.array([requirements[o] for o in owners], dtype=float)
    if (
        np.any(eps <= 0)
        or np.any(eps > 1)
        or any(not 0 <= float(c) <= 1 for c in case.reported_costs.values())
    ):
        raise ValueError(
            "this specialization requires U[0,1] total contract valuations and epsilon in (0,1]"
        )
    budget = float(case.budget)
    low = 0.0
    high = max(1.0, math.sqrt(budget) / float(np.min(eps)))
    for _ in range(80):
        scale = (low + high) / 2
        thresholds = np.minimum(1.0, scale * eps)
        if float(np.sum(thresholds**2)) <= budget:
            low = scale
        else:
            high = scale
    thresholds = np.minimum(1.0, low * eps)
    selected = tuple(
        o for i, o in enumerate(owners) if float(case.reported_costs[o]) <= thresholds[i]
    )
    payments = {o: Decimal(str(thresholds[owners.index(o)])) for o in selected}
    if selected:
        probabilities = pe_count_probabilities(
            [case.metadata["private_bits"][o] for o in selected],
            [requirements[o] for o in selected],
        )
        sampled_count = int(np.random.default_rng(seed).choice(len(probabilities), p=probabilities))
        estimate = n / len(selected) * sampled_count
    else:
        estimate = n / 2
    return _outcome(
        selected,
        payments,
        dict(
            private_query_estimate=float(estimate),
            privacy_epsilon=1.0 if np.all(eps == 1) else None,
            privacy_epsilons={o: requirements[o] for o in selected},
            expected_payment=float(np.sum(thresholds**2)),
            native_budget_contract="expected_payment",
            sampling_correction="n/selected_count on count output; empty purchase returns public midpoint",
            source="Zhang, Beltran and Liu (UAI 2020), count-query / independent uniform-prior specialization",
            release_scope="Noisy count only; benchmark evaluator truth and reproducibility seeds are outside the private release.",
        ),
    )


def fixed_posted_count(case: ProcurementInput, seed):
    offer = float(case.budget) / len(case.seller_ids)
    selected = tuple(o for o in case.seller_ids if float(case.reported_costs[o]) <= offer)
    estimate = (
        sum(case.metadata["private_bits"][o] for o in selected)
        + (len(case.seller_ids) - len(selected)) / 2
    )
    estimate += np.random.default_rng(seed).laplace(0.0, 1.0)
    return _outcome(
        selected,
        {o: Decimal(str(offer)) for o in selected},
        dict(
            private_query_estimate=float(estimate),
            privacy_epsilon=1.0,
            native_budget_contract="hard_ex_post",
            role="benchmark_native_comparator",
        ),
    )


def run_private_count(output: Path, root: Path):
    if output.exists() and any(output.iterdir()):
        raise ValueError("output must be empty")
    output.mkdir(parents=True, exist_ok=True)
    protocol = dict(
        study_id="private-count-completion-v1",
        owner_counts=[8, 32, 128],
        budget_fractions=[0.1, 0.3, 0.6],
        prevalences=[0.2, 0.5, 0.8],
        cost_replicates=8,
        noise_seeds=list(range(601, 617)),
        methods=["fairquery_fixed_budget", "single_minded_count_pe", "fixed_posted_count"],
        primary_references={
            "fairquery_fixed_budget": "Ghosh and Roth, Selling Privacy at Auction",
            "single_minded_count_pe": "Zhang, Beltran and Liu, UAI 2020",
        },
        common_cost_model="Independent U[0,1] linear per-epsilon costs; common epsilon ceiling one. SMQ purchases its fixed epsilon=1 contract.",
        native_contracts={
            "fairquery_fixed_budget": "hard_ex_post",
            "single_minded_count_pe": "expected_payment",
            "fixed_posted_count": "hard_ex_post",
        },
        aggregation="Noise draws within cost case, then cost replicates within fixed n/budget/prevalence cell. All scenarios are synthetic.",
        claim_scope="Complete counting-query specialization, not median or linear-predictor replication. Native expected-payment and hard-budget contracts stay separate; no universal frontier.",
    )
    registry = build_registry()
    fair = registry.create("fairquery_fixed_budget")
    cases = []
    rows = []
    for n in protocol["owner_counts"]:
        for prevalence in protocol["prevalences"]:
            for replicate in range(protocol["cost_replicates"]):
                rng = np.random.default_rng(811 + n + replicate * 1000 + int(prevalence * 10))
                owners = tuple(f"p{i}" for i in range(n))
                bits = dict(zip(owners, map(int, rng.random(n) < prevalence), strict=True))
                costs = dict(zip(owners, map(float, rng.random(n)), strict=True))
                for fraction in protocol["budget_fractions"]:
                    identity = f"n{n}-p{prevalence}-r{replicate}-b{fraction}"
                    budget = n * fraction
                    raw = dict(
                        case_id=identity,
                        owners=owners,
                        bits=bits,
                        costs=costs,
                        budget=budget,
                        prevalence=prevalence,
                        replicate=replicate,
                        budget_fraction=fraction,
                    )
                    cases.append(raw)
                    public = ProcurementInput(
                        owners,
                        {o: Decimal(str(c)) for o, c in costs.items()},
                        Decimal(str(budget)),
                        lambda ids: float(len(ids)),
                        metadata={
                            "private_bits": bits,
                            "privacy_requirements": {o: 1.0 for o in owners},
                        },
                    )
                    for method in protocol["methods"]:
                        for seed in protocol["noise_seeds"]:
                            outcome = (
                                fair.allocate(public, seed)
                                if method == "fairquery_fixed_budget"
                                else smq_count(public, seed)
                                if method == "single_minded_count_pe"
                                else fixed_posted_count(public, seed)
                            )
                            paid = sum(float(p.amount) for p in outcome.payments)
                            epsilon = float(outcome.diagnostics["privacy_epsilon"])
                            ir = all(
                                sum(float(p.amount) for p in outcome.payments if p.payee_id == o)
                                + 1e-9
                                >= costs[o] * epsilon
                                for o in outcome.selected_ids
                            )
                            estimate = float(outcome.diagnostics["private_query_estimate"])
                            truth = sum(bits.values())
                            expected = outcome.diagnostics.get("expected_payment")
                            native_ok = (
                                expected <= budget + 1e-9
                                if expected is not None
                                else paid <= budget + 1e-9
                            )
                            rows.append(
                                dict(
                                    case_id=identity,
                                    owners=n,
                                    prevalence=prevalence,
                                    budget_fraction=fraction,
                                    replicate=replicate,
                                    method_id=method,
                                    seed=seed,
                                    estimate=estimate,
                                    truth=truth,
                                    absolute_error=abs(estimate - truth),
                                    squared_error=(estimate - truth) ** 2,
                                    total_payment=paid,
                                    hard_budget_feasible=paid <= budget + 1e-9,
                                    expected_payment=expected,
                                    native_budget_contract=protocol["native_contracts"][method],
                                    native_contract_met=native_ok,
                                    seller_ir=ir,
                                    privacy_ceiling_met=epsilon <= 1 + 1e-10,
                                    purchased_privacy=len(outcome.selected_ids) * epsilon,
                                    outcome=serialize_outcome("procurement", outcome),
                                )
                            )
    for name, payload in [("protocol.json", protocol), ("cases.json", cases)]:
        (output / name).write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    with (output / "outcomes.jsonl").open("w") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True) + "\n")
    grouped = defaultdict(list)
    for r in rows:
        grouped[(r["owners"], r["prevalence"], r["budget_fraction"], r["method_id"])].append(r)
    summary = []
    for (n, p, b, m), rs in sorted(grouped.items()):
        summary.append(
            dict(
                owners=n,
                prevalence=p,
                budget_fraction=b,
                method_id=m,
                cost_cases=protocol["cost_replicates"],
                noise_draws_per_case=len(protocol["noise_seeds"]),
                rmse=math.sqrt(float(np.mean([r["squared_error"] for r in rs]))),
                mean_absolute_error=float(np.mean([r["absolute_error"] for r in rs])),
                hard_budget_feasible_fraction=float(
                    np.mean([r["hard_budget_feasible"] for r in rs])
                ),
                native_contract_met_fraction=float(np.mean([r["native_contract_met"] for r in rs])),
                mean_payment=float(np.mean([r["total_payment"] for r in rs])),
                mean_purchased_privacy=float(np.mean([r["purchased_privacy"] for r in rs])),
            )
        )
    with (output / "contract_comparison.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(summary[0]))
        w.writeheader()
        w.writerows(summary)
    result = dict(
        case_count=len(cases),
        outcome_count=len(rows),
        primary_method_count=2,
        independent_primary_papers=2,
        native_comparator_count=1,
        native_contract_failures=sum(not r["native_contract_met"] for r in rows),
        ir_failures=sum(not r["seller_ir"] for r in rows),
        privacy_ceiling_failures=sum(not r["privacy_ceiling_met"] for r in rows),
        hard_budget_failures_by_method={
            m: sum(not r["hard_budget_feasible"] for r in rows if r["method_id"] == m)
            for m in protocol["methods"]
        },
        claim_scope=protocol["claim_scope"],
    )
    (output / "summary.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    seal_artifacts(
        output,
        [Path(__file__), root / "benchmark/src/datamechbench/methods/privacy_procurement.py"],
    )
    return result
