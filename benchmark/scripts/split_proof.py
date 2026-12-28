"""Exhaust an integer query-count split and verify every terminal bound exactly."""

import json
import sys
from fractions import Fraction
from pathlib import Path

import numpy as np
from scipy.optimize import linprog
from shared_queries import certify, lower, matrix


def bound(A, b):
    sol = linprog(np.ones(A.shape[1]), -A, -b, bounds=(0, 1))
    if not sol.success:
        raise ValueError(sol.message)
    return sol.fun, sol.x, sol.ineqlin.marginals


def groups(a):
    for i, row in enumerate(a):
        for t in sorted(set(map(int, row)) - {0}):
            yield (i, t), (row >= t).astype(int)


def prove(A, b, target, rows, depth=0):
    val, x, y = bound(A, b)
    if val > target - 1 + 1e-7:
        return [str(Fraction(float(-v)).limit_denominator(10**8)) for v in y]
    if depth > 16:
        raise ValueError("deep")
    options = []
    for k, r in rows.items():
        f = float(r @ x)
        if 1e-6 < f - int(f) < 0.999999:
            options.append((abs(f - int(f) - 0.5), k, int(f)))
    best = -1
    for _, k, m in sorted(options)[:20]:
        r = rows[k]
        left, rhs = children(A, b, r, m)
        v, u = bound(*left)[0] - val, bound(*rhs)[0] - val
        score = (max(0, v) + 1e-6) * (max(0, u) + 1e-6)
        if score > best:
            best = score
            branch = k, m, left, rhs
    k, m, left, rhs = branch
    return dict(
        key=list(k),
        cut=m,
        left=prove(*left, target, rows, depth + 1),
        right=prove(*rhs, target, rows, depth + 1),
    )


def children(A, b, r, m):
    return (np.vstack((A, -r)), np.append(b, -m)), (np.vstack((A, r)), np.append(b, m + 1))


def verify(A, b, rows, node):
    if isinstance(node, list):
        return lower(A, b, node), 1
    m = node["cut"]
    if type(m) is not int:
        raise ValueError("noninteger")
    left, rhs = children(A, b, rows[tuple(node["key"])], m)
    x, i = verify(*left, rows, node["left"])
    y, j = verify(*rhs, rows, node["right"])
    return min(x, y), i + j


def run(root, check):
    data = json.loads((root / "transfer_checks_v1/contrast.json").read_text())
    plans = json.loads((root / "audit_v1/queries.json").read_text())
    certify(root, plans)
    _, s, d = matrix(data["equal"]["comparisons"])
    a = abs(s)
    b = a.sum(axis=1) - d // 500
    target = plans["equal"]["schedules"]["0.1"]["queries"]
    rows = dict(groups(a))
    path = root / "audit_v1/proof.json"
    tree = json.loads(path.read_text()) if check else prove(a, b, target, rows)
    lb, n = verify(a, b, rows, tree)
    if lb != target:
        raise ValueError("insufficient certificate")
    if not check:
        path.write_text(json.dumps(tree) + "\n")
    print(lb, n)


if __name__ == "__main__":
    run(Path(sys.argv[1]), "--verify" in sys.argv)
