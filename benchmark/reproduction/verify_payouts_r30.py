"""Check the released payment tables independently from the offline HTML data."""

import json
import sys
from collections import Counter
from fractions import Fraction
from pathlib import Path
from statistics import mean


def pay(scores, mode):
    n = len(scores)
    if mode == "proportional":
        z = [max(0, x) for x in scores]
        return [Fraction(3 * x, sum(z)) if sum(z) else Fraction(3, n) for x in z]

    def cumulative(k):
        if mode == "tiered":
            return [Fraction(0), Fraction(3, 2), Fraction(5, 2), Fraction(3)][min(3, k)]
        slots = 3 if mode == "pool3" else int(mode)
        return Fraction(3 * min(slots, k), slots)

    def expected(x):
        start = sum(s > x for s in scores)
        end = sum(s >= x for s in scores)
        return (cumulative(end) - cumulative(start)) / (end - start)

    return list(map(expected, scores))


def verify(package):
    repo = (package / "benchmark/scripts").is_dir()
    demo = package / ("benchmark/outreach/r29" if repo else "demo")
    studies = package / ("benchmark/outputs" if repo else "studies")
    html = (demo / "index.html").read_text()
    data, names, _ = json.JSONDecoder().raw_decode(html.split("const [data,names,report]=")[1])[0]
    table = json.loads((studies / "audit_v1/payout_design.json").read_text())
    results = {}
    for mode in ("1", "2", "3", "4", "5", "6", "pool3", "tiered", "proportional"):
        diffs = {s: 0 for s in names}
        for rule in ("banzhaf", "shapley"):
            totals = Counter()
            changes = []
            for key, (_, left, right) in data.items():
                src, _, i, r, q = key.split("-")
                if q != "50" or r != rule:
                    continue
                i = int(i)
                before = pay(left[0], mode)
                scores = right[0].copy()
                if mode == "pool3":
                    scores[i] += scores.pop()
                after = pay(scores, mode)
                if len(after) == 9:
                    after[i] += after.pop()
                change = after[i] - before[i]
                changes.append(change)
                diffs[src] += (1 if r == "banzhaf" else -1) * int(change > 0)
                totals.update(
                    gain=int(change > 0),
                    loss=int(change < 0),
                    gain_over_tenth=int(change > Fraction(1, 10)),
                    rivals_only=int(change == 0 and before != after),
                )
            if (
                len(changes) != 432
                or dict(totals, mean_change=round(float(mean(changes)), 8)) != table[rule][mode]
            ):
                raise ValueError((mode, rule))
        totals = list(diffs.values())
        omitted = [(sum(totals) - x) * 100 / 408 for x in totals]
        results[mode] = dict(
            task_gain_count_difference=diffs,
            negative=sum(v < 0 for v in totals),
            ties=totals.count(0),
            positive=sum(v > 0 for v in totals),
            omit_one_pp=[min(omitted), max(omitted)],
        )
    return results


if __name__ == "__main__":
    print(json.dumps(verify(Path(sys.argv[1])), indent=2))
