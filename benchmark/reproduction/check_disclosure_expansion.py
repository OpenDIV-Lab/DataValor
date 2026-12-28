"""Independent replay from all 128 coalition values in each expanded game."""

import json
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from statistics import mean
from sys import argv


def evaluate(v, test, ids, seller):
    masks = [
        sum(1 << j for j in {owner for k, owner in enumerate(ids) if m >> k & 1})
        for m in range(1 << len(ids))
    ]
    values = [v[m] for m in masks]
    scores = [
        sum(values[m | bit] - values[m] for m in range(len(masks)) if not m & bit)
        for bit in (1 << k for k in range(len(ids)))
    ]
    available = [k for k, score in enumerate(scores) if score > 0]
    choices = list(combinations(available, min(len(available), 3)))
    totals = [sum(scores[k] for k in c) for c in choices]
    draws = [c for c, t in zip(choices, totals, strict=True) if t == max(totals)]
    receipts = mean(Fraction(sum(ids[k] == seller for k in c)) for c in draws)
    utility = mean(Fraction(test[masks[sum(1 << k for k in c)]]) for c in draws)
    return scores, receipts, utility


def check(folder):
    games, results = [
        json.loads((folder / f"disclosure_{key}.json").read_text()) for key in ("games", "results")
    ]
    count = 0
    for source, group in games.items():
        paid = control = loss = Fraction(0)
        for g in group:
            attempts = 0
            changes = []
            for i in range(6):
                ids = list(range(6))
                args = g["validation"], g["test"]
                scores, base, u = evaluate(*args, ids, i)
                _, payment, v = evaluate(*args, ids + [i], i)
                count += 1
                changes.append(payment - base)
                if (
                    scores[i] > 0
                    and sum(2 * x >= scores[i] for j, x in enumerate(scores) if j != i) < 2
                ):
                    attempts += 1
                    paid += payment - base
                    loss += u - v
            control += mean(changes) * attempts
        row = results["blocks"][source]["all"]
        for field, value in (("select", paid), ("random", control), ("buyer_loss", loss / 1000000)):
            if float(value / (6 * len(group))) != row[field]:
                raise ValueError((source, field))
    if count != 1440:
        raise ValueError(count)
    print(count, "expanded games verified")


if __name__ == "__main__":
    check(Path(argv[1]))
