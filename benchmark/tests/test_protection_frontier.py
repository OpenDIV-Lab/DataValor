"""Compare the two optima against an independent enumeration of realized exits."""

import importlib.util
from decimal import Decimal
from itertools import product
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "protection_frontier", Path(__file__).resolve().parents[1] / "scripts/protection_frontier.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_risk_objectives_can_require_different_payments():
    # The first two suppliers cover the same point. Only the third covers another.
    scores = [0, 1, 1, 1, 3, 4, 4, 4]
    costs = list(map(Decimal, ("1", "1", "2")))
    for cents in (0, 9, 10, 19, 20, 30, 40):
        budget = Decimal(4) + Decimal(cents) / 100
        masks = module.frontier(scores, costs, budget, 7)
        candidates = []
        for flags in product([0, 1], repeat=3):
            if (
                sum(c * (1 + Decimal("0.1") * flag) for c, flag in zip(costs, flags, strict=True))
                > budget
            ):
                continue
            mask = sum(flag << i for i, flag in enumerate(flags))
            retained = sum(scores[7 if flags[i] else 7 ^ (1 << i)] for i in range(3))
            candidates.append((mask, sum(flags), retained))
        assert masks["coverage"] in {
            m for m, _, s in candidates if s == max(x[2] for x in candidates)
        }
        assert masks["cheapest"] in {
            m for m, n, _ in candidates if n == max(x[1] for x in candidates)
        }
        if cents == 20:
            assert masks == {"cheapest": 3, "coverage": 4, "proportional": 0}
