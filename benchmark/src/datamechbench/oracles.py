"""Evaluator-owned allocation oracles used as metric denominators."""

from __future__ import annotations

import itertools
from decimal import Decimal

from .models import AllocationRecord, MarketOutcome, ProcurementCase


def procurement_allocation_oracle(case: ProcurementCase) -> MarketOutcome:
    """Return the exact budget-feasible allocation for one finite case.

    The oracle is evaluator evidence, not a compared market mechanism.  It uses
    the case's declared exact allocation when present and otherwise enumerates
    the finite seller set under the public reported-cost budget constraint.
    """

    declared = case.metadata.get("exact_optimum")
    if declared is not None:
        selected = tuple(str(seller) for seller in declared)
        if not set(selected) <= set(case.public.seller_ids):
            raise ValueError("declared procurement optimum contains an unknown seller")
        cost = sum(
            (case.public.reported_costs[seller] for seller in selected),
            Decimal("0"),
        )
        if cost > case.public.budget:
            raise ValueError("declared procurement optimum exceeds the budget")
        utility = float(case.public.utility(selected))
        declared_utility = case.metadata.get("exact_opt_utility")
        if declared_utility is not None and abs(utility - float(declared_utility)) > 1e-9:
            raise ValueError("declared procurement optimum utility is inconsistent")
        source = "declared_exact_optimum"
    else:
        sellers = case.public.seller_ids
        if len(sellers) > 24:
            raise ValueError("finite procurement oracle is limited to 24 sellers")
        selected = ()
        utility = float("-inf")
        cost = Decimal("Infinity")
        for count in range(len(sellers) + 1):
            for subset in itertools.combinations(sellers, count):
                subset_cost = sum(
                    (case.public.reported_costs[seller] for seller in subset),
                    Decimal("0"),
                )
                if subset_cost > case.public.budget:
                    continue
                subset_utility = float(case.public.utility(subset))
                if (
                    subset_utility > utility
                    or (subset_utility == utility and subset_cost < cost)
                    or (
                        subset_utility == utility
                        and subset_cost == cost
                        and subset < selected
                    )
                ):
                    selected = subset
                    utility = subset_utility
                    cost = subset_cost
        source = "finite_subset_enumeration"

    return MarketOutcome(
        selected_ids=selected,
        allocations=tuple(
            AllocationRecord(seller, "buyer", (seller,)) for seller in selected
        ),
        diagnostics={
            "allocation_oracle": source,
            "allocation_utility": utility,
            "reported_cost": str(cost),
            "payment_semantics": "not_applicable_allocation_oracle",
        },
    )


__all__ = ["procurement_allocation_oracle"]

