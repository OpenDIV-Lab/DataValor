"""Standalone rational proof checker. No optimizer or numerical packages required."""

import json
import sys
from collections import defaultdict
from fractions import Fraction
from math import ceil
from pathlib import Path


def check(root):
    contrasts = json.loads((root / "transfer_checks_v1/contrast.json").read_text())["equal"][
        "comparisons"
    ]
    plan = json.loads((root / "audit_v1/queries.json").read_text())["equal"]
    tree = json.loads((root / "audit_v1/proof.json").read_text())
    rows = []
    for rec in contrasts.values():
        row = defaultdict(int)
        for b, m, w in rec["terms"]:
            if m:
                row[b, m] += Fraction(w)
        rows.append({k: abs(w) for k, w in row.items()})
    keys = sorted(set().union(*rows))
    if len(rows) != 18 or list(map(list, keys)) != plan["keys"]:
        raise ValueError("key set")
    query = plan["schedules"]["0.1"]["indices"]
    if len(query) != len(set(query)) or any(
        type(i) is not int or i < 0 or i >= len(keys) for i in query
    ):
        raise ValueError("index")
    chosen = {keys[i] for i in query}
    for row in rows:
        if sum(w for k, w in row.items() if k not in chosen) > Fraction(1, 500):
            raise ValueError("error budget")
    scale = 1310400
    if any((w * scale).denominator != 1 for row in rows for w in row.values()):
        raise ValueError("nonintegral weights")
    constraints = [
        ([v.get(k, 0) * scale for k in keys], sum(v.values()) * scale - scale // 500) for v in rows
    ]

    def visit(node, links):
        if isinstance(node, dict):
            i, q = node["key"]
            cut = node["cut"]
            if type(cut) is not int:
                raise ValueError("fractional split")
            coeff = [int(x >= q) for x in constraints[i][0]]
            return visit(node["left"], links + [(list(map(int.__neg__, coeff)), -cut)]) + visit(
                node["right"], links + [(coeff, cut + 1)]
            )
        y = list(map(Fraction, node))
        if min(y) < 0:
            raise ValueError("negative multiplier")
        gain = Fraction()
        loads = [Fraction()] * len(keys)
        for (coefs, rhs), mult in zip(constraints + links, y, strict=True):
            if mult:
                gain += mult * rhs
                for j, c in enumerate(coefs):
                    if c:
                        loads[j] += mult * c
        if ceil(gain - sum(max(0, v - 1) for v in loads)) < len(query):
            raise ValueError("weak leaf")
        return 1

    leaves = visit(tree, [])
    return dict(comparisons=len(rows), leaves=leaves, optimal=len(query))


if __name__ == "__main__":
    print(json.dumps(check(Path(sys.argv[1]))))
