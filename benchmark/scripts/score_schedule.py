"""Execute a certified sparse request list with an explicit utility oracle."""

import json
import sys
from fractions import Fraction
from pathlib import Path

from shared_queries import certify


def estimate(row, sealed, pp, oracle):
    selected = {tuple(sealed["keys"][j]) for j in sealed["schedules"][pp]["indices"]}
    cache = {k: oracle(*k) for k in sorted(selected)}
    results = {}
    for name, cell in row["comparisons"].items():
        center = radius = 0
        for bank, m, w in cell["terms"]:
            coef = 100 * float(Fraction(w))
            if not m or (bank, m) in selected:
                if not m and (bank, 0) not in cache:
                    cache[bank, 0] = oracle(bank, 0)
                u = cache[bank, m]
                if not 0 <= u <= 1:
                    raise ValueError("score range")
                center += coef * u
            else:
                center += coef / 2
                radius += abs(coef) / 2
        results[name] = dict(center=center, radius=radius)
    return results


def run(root):
    data = json.loads((root / "audit_v1/queries.json").read_text())
    certify(root, data)
    truth = json.loads((root / "transfer_checks_v1/contrast.json").read_text())
    tables = {}

    def oracle(k, m):
        def get(name):
            if name not in tables:
                tables[name] = json.loads(
                    (
                        root / "independent_holdout_v1/evaluation/games" / (name + ".json")
                    ).read_text()
                )["test_utility"]
            return tables[name][m]

        return (get(k) + get(k.replace("--forest", "--logistic"))) / 2

    results = {}
    for k, r in truth.items():
        results[k] = {}
        for pp in data[k]["schedules"]:
            est = estimate(r, data[k], pp, oracle)
            deviations = []
            for key, w in est.items():
                err = abs(r["gaps"][key] - w["center"])
                if err > w["radius"] + 1e-10 or w["radius"] > float(pp) + 1e-10:
                    raise ValueError("uncovered")
                deviations.append(err)
            results[k][pp] = dict(max_error=max(deviations), estimates=est)
    return results


if __name__ == "__main__":
    root = Path(sys.argv[1])
    path = root / "audit_v1/estimates.json"
    data = json.dumps(run(root), indent=2) + "\n"
    if "--verify" in sys.argv:
        if path.read_text() != data:
            raise ValueError("estimate drift")
    else:
        path.write_text(data)
