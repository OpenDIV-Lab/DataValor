"""Seller-level exposure and unpaid commitments conditional on voluntary withdrawal."""

import json
import sys
from collections import Counter, defaultdict
from decimal import Decimal as D
from pathlib import Path


def study(root):
    profiles = json.loads((root / "independent_holdout_v1/price_profiles.json").read_text())
    modes = Counter(p["platform"] for p in profiles)
    cells = defaultdict(lambda: [D(0)] * 5)
    for line in (root / "linked_v1/six.jsonl").read_text().splitlines():
        r = json.loads(line)
        if (r["n"], r["mode"], r["shock"]) != (8, "equal", "uniform"):
            continue
        bank = f"{r['dataset_family']}--s{r['seed']}--feature_cluster--forest.json"
        sizes = json.loads((root / "screen_inputs_v1/selection/games" / bank).read_text())["sizes"]
        costs = list(map(D, r["prices"]))
        paid = {int(k[1:]): D(x) for k, x in r["receipts"].items()}
        total = sum(paid.values())
        ask = sum(costs[j] for j in paid)
        w = D(str(r["weight"])) / modes[r["platform"]]
        for label, values in [("size", sizes), ("ask", costs)]:
            for rank, i in enumerate(sorted(range(8), key=lambda j: (values[j], j))):
                for rule in ["original", "proportional"]:
                    for method in [r["method"], "all"]:
                        cell = cells[f"{label}-{'low' if rank < 4 else 'high'}-{rule}-{method}"]
                        cell[0] += w
                        if i not in paid:
                            continue
                        p = paid[i] if rule == "original" else total * costs[i] / ask
                        probability = D("0.25") if p < D("1.1") * costs[i] else D(0)
                        cell[1] += w
                        cell[2] += w * probability
                        cell[3] += w * p
                        cell[4] += w * p * probability
    return {
        k: dict(
            selection=float(100 * b / a),
            refusal=float(100 * c / b) if b else None,
            unpaid=float(100 * e / d) if d else None,
            received=float((d - e) / a),
        )
        for k, (a, b, c, d, e) in cells.items()
    }


if __name__ == "__main__":
    root = Path(sys.argv[1])
    path = root / "audit_v1/sellers.json"
    data = json.dumps(study(root), indent=2) + "\n"
    if "--verify" in sys.argv:
        if data != path.read_text():
            raise ValueError("seller drift")
    else:
        path.write_text(data)
