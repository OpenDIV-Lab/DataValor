"""Compare two matched settlement ledgers, using only Python's standard library."""

import argparse
import csv
import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path


def compare(rows):
    sales = defaultdict(dict)
    for r in rows:
        arm = r["policy"]
        if arm not in ("before", "after"):
            raise ValueError("unknown policy")
        key = tuple(r[k].strip() for k in ("source", "market", "buyer"))
        if not all(key) or key in sales[arm]:
            raise ValueError("empty or duplicate buyer key")
        payment, value = (Decimal(r[k]) for k in ("payment", "test_value"))
        if not all(x.is_finite() and x >= 0 for x in (payment, value)):
            raise ValueError("invalid settlement")
        sales[arm][key] = payment, value
    old, new = sales["before"], sales["after"]
    if not old or not new:
        raise ValueError("both policies need sales")
    shared = old.keys() & new.keys()
    if any(old[k][1] != new[k][1] for k in shared):
        raise ValueError("test value changed for a shared buyer")

    def loss(data, keys):
        return sum(data[k][0] > data[k][1] for k in keys)

    a, b = len(old), len(new)
    x, y = loss(old, old), loss(new, new)
    price = loss(new, shared) - loss(old, shared)
    turnover = loss(new, new.keys() - shared) - loss(old, old.keys() - shared)
    # Change from the old to the new denominator after differencing counts.
    dilution = x * (1 / b - 1 / a)
    return dict(
        before=a,
        after=b,
        shared=len(shared),
        lost_before=x,
        lost_after=y,
        gap_pp=100 * (y / b - x / a),
        payment_pp=100 * price / b,
        turnover_pp=100 * turnover / b,
        denominator_pp=100 * dilution,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    with parser.parse_args().csv.open(newline="", encoding="utf-8") as f:
        print(json.dumps(compare(csv.DictReader(f)), indent=2))
