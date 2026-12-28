"""Jointly minimize distinct utility queries for many payment contrasts."""

import json
import math
import sys
from fractions import Fraction
from pathlib import Path

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, linprog, milp


def matrix(comparisons):
    keys = sorted({(b, m) for r in comparisons.values() for b, m, w in r["terms"] if m})
    denom = math.lcm(
        *(Fraction(w).denominator for r in comparisons.values() for b, m, w in r["terms"])
    )
    index = {k: i for i, k in enumerate(keys)}
    A = np.zeros((len(comparisons), len(keys)), dtype=np.int64)
    for i, r in enumerate(comparisons.values()):
        for b, m, w in r["terms"]:
            if m:
                A[i, index[b, m]] += int(Fraction(w) * denom)
    return keys, A, denom


def lower(a, need, dual):
    y = list(map(Fraction, dual))
    if len(y) != len(need) or min(y) < 0:
        raise ValueError("dual sign")
    penalty = sum(
        max(0, sum(int(v) * w for v, w in zip(row, y, strict=True) if w) - 1) for row in a.T
    )
    return math.ceil(sum(int(v) * w for v, w in zip(need, y, strict=True)) - penalty)


def solve(a, denom, pp):
    slack = math.floor(Fraction(str(pp)) * denom / 50)
    need = a.sum(axis=1) - slack
    ones = np.ones(a.shape[1])
    cuts, rhs = a, need
    lp = linprog(ones, -cuts, -rhs, bounds=(0, 1))
    if not lp.success:
        raise RuntimeError(lp.message)
    dual = [str(Fraction(float(-x)).limit_denominator(10**8)) for x in lp.ineqlin.marginals]
    lb = lower(cuts, rhs, dual)
    opt = milp(
        ones,
        integrality=ones,
        bounds=Bounds(0, 1),
        constraints=LinearConstraint(a, need, np.inf),
        options={"mip_rel_gap": 0.0, "time_limit": 20.0},
    )
    if not opt.success:
        raise RuntimeError(opt.message)
    x = np.rint(opt.x).astype(int)
    if not np.isin(x, [0, 1]).all() or np.any(a @ x < need) or x.sum() < lb:
        raise ValueError("infeasible")
    return dict(
        queries=int(x.sum()),
        lower=lb,
        dual=dual,
        indices=np.flatnonzero(x).tolist(),
        radius_pp=float(50 * max(a @ (1 - x)) / denom),
    )


def run(root):
    data = json.loads((root / "transfer_checks_v1/contrast.json").read_text())
    result = {}
    for name, row in data.items():
        keys, signed, denom = matrix(row["comparisons"])
        schedules = {str(t): solve(abs(signed), denom, t) for t in [0.05, 0.1, 0.25, 0.5, 1]}
        result[name] = dict(keys=keys, schedules=schedules)
        print(name, [(t, s["queries"], s["lower"]) for t, s in schedules.items()], flush=True)
    return result


def check(row, schedules):
    keys, signed, denom = matrix(row["comparisons"])
    if schedules["keys"] != list(map(list, keys)):
        raise ValueError("query keys")
    a = abs(signed)
    for pp, w in schedules["schedules"].items():
        slack = math.floor(Fraction(pp) * denom / 50)
        x = np.zeros(len(keys), dtype=int)
        ids = w["indices"]
        if len(set(ids)) != len(ids) or not all(type(i) is int and 0 <= i < len(x) for i in ids):
            raise ValueError("indices")
        x[ids] = 1
        missing = a @ (1 - x)
        if (
            len(ids) != w["queries"]
            or max(missing) > slack
            or float(50 * max(missing) / denom) != w["radius_pp"]
        ):
            raise ValueError("infeasible query list")
        bound = lower(a, a.sum(axis=1) - slack, w["dual"])
        if bound != w["lower"] or bound > len(ids):
            raise ValueError("incorrect lower bound")


def certify(root, data):
    contrasts = json.loads((root / "transfer_checks_v1/contrast.json").read_text())
    if set(data) != set(contrasts):
        raise ValueError("missing panel")
    for name, row in contrasts.items():
        if set(data[name]["schedules"]) != {"0.05", "0.1", "0.25", "0.5", "1"}:
            raise ValueError("missing tolerance")
        check(row, data[name])


if __name__ == "__main__":
    root = Path(sys.argv[1])
    out = root / "audit_v1/queries.json"
    if "--verify" not in sys.argv:
        out.write_text(json.dumps(run(root), indent=2) + "\n")
    certify(root, json.loads(out.read_text()))
