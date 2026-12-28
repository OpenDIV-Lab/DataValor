"""Independent finite, rational checks of paper-defined procurement rules.

This reference does not import any native selection/payment helper. It uses
explicit subsets and algebraic price breakpoints rather than the production
NumPy optimum and 64-step payment bisection. It is a separately derived
benchmark check, not independently authored external software or a new theorem.
"""

from __future__ import annotations

import itertools
from decimal import Decimal, localcontext
from fractions import Fraction

import numpy as np


def subsets(items):
    return (s for n in range(len(items) + 1) for s in itertools.combinations(items, n))


def rational_table(values):
    return tuple(Fraction(str(x)) for x in values)


def allocation(method, costs, budget, values, seed=0):
    n = len(costs)
    eligible = tuple(i for i in range(n) if 0 <= costs[i] <= budget)
    if not eligible:
        return ()
    base = values[0]

    def v(selected):
        return values[sum(1 << i for i in selected)] - base

    best = min(eligible, key=lambda i: (-v((i,)), i))

    def opt(exclude=()):
        pool = [i for i in eligible if i not in exclude]
        return max(v(s) for s in subsets(pool) if sum((costs[i] for i in s), Fraction(0)) <= budget)

    rule = method
    if method == "cgl_randomized":
        rule = "cgl_half" if np.random.default_rng(seed).random() < 0.6 else "singleton"
    if method == "jt_random_eom":
        rule = "jt_half_opt" if np.random.default_rng(seed).random() < 0.5 else "singleton"
    if method == "cgl_deterministic":
        with localcontext() as context:
            context.prec = 60
            e = Decimal(1).exp()
            k = (1 + 4 * e + (1 + 24 * e * e).sqrt()) / (2 * (e - 1))
            if k * Decimal(v((best,)).numerator) / Decimal(v((best,)).denominator) >= Decimal(
                opt((best,)).numerator
            ) / Decimal(opt((best,)).denominator):
                return (best,)
        rule = "cgl_half"
    if method == "jt_deterministic_eom":
        with localcontext() as context:
            context.prec = 60
            k = (Decimal(17).sqrt() - 3) / 4
            if Decimal(v((best,)).numerator) / Decimal(v((best,)).denominator) >= k * Decimal(
                opt((best,)).numerator
            ) / Decimal(opt((best,)).denominator):
                return (best,)
        rule = "jt_half_opt"
    if rule == "singleton":
        return (best,)
    target = opt() / 2 if rule == "jt_half_opt" else None
    gamma = Fraction(1) if rule == "generalized_proportional_share" else Fraction(1, 2)
    chosen = []
    while True:
        gains = {i: v((*chosen, i)) - v(chosen) for i in eligible if i not in chosen}
        gains = {i: g for i, g in gains.items() if g > 0}
        if not gains:
            break
        i = min(
            gains,
            key=lambda i: (-(float("inf") if costs[i] == 0 else gains[i] / costs[i]), -gains[i], i),
        )
        new_value = v((*chosen, i))
        if rule == "jt_half_opt":
            accept = new_value <= target
        else:
            accept = costs[i] * new_value <= gamma * budget * gains[i]
        if not accept:
            break
        chosen.append(i)
    return tuple(chosen)


def critical_breakpoints(actor, costs, budget, values):
    n = len(costs)
    other = [i for i in range(n) if i != actor]
    points = {Fraction(0), budget}
    base = values[0]

    def v(items):
        return values[sum(1 << i for i in items)] - base

    for s in subsets(other):
        points.add(budget - sum((costs[i] for i in s), Fraction(0)))
        marginal = v((*s, actor)) - v(s)
        if marginal <= 0:
            continue
        total = v((*s, actor))
        if total > 0:
            points.add(budget * marginal / total)
            points.add(budget * marginal / (2 * total))
        for j in other:
            if j in s:
                continue
            competitor = v((*s, j)) - v(s)
            if competitor > 0:
                points.add(costs[j] * marginal / competitor)
    return sorted(p for p in points if 0 <= p <= budget)


def critical_payment(method, actor, costs, budget, values, seed=0):
    """Find the last winning open interval in the complete algebraic partition.

    Monotonicity is the cited rule's domain assumption. Boundary-adjacent
    membership is checked; no production bisection or allocation helper is used.
    """

    def wins(price):
        reports = list(costs)
        reports[actor] = price
        return actor in allocation(method, tuple(reports), budget, values, seed)

    if wins(budget):
        return budget
    points = critical_breakpoints(actor, costs, budget, values)
    low = -1
    high = len(points) - 1
    while high - low > 1:
        middle = (low + high) // 2
        probe = (points[middle] + points[middle + 1]) / 2
        if wins(probe):
            low = middle
        else:
            high = middle
    boundary = points[low + 1]
    if low >= 0 and not wins((points[low] + boundary) / 2):
        raise ValueError("last winning interval missing")
    if low + 2 < len(points) and wins((boundary + points[low + 2]) / 2):
        raise ValueError("critical interval is not a boundary")
    return boundary
