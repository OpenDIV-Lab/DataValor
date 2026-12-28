"""Two predeclared source-level sign tests, with complete block reporting."""

import json
import sys
from math import comb
from pathlib import Path

import numpy as np
from datamechbench.runner import build_registry
from identity_slots import choices


def sign(d):
    p = sum(x > 0 for x in d)
    n = sum(x != 0 for x in d)
    return dict(
        positive=p, n=n, p=min(1.0, 2 * sum(comb(n, j) for j in range(min(p, n - p) + 1)) / 2**n)
    )


def audit(root):
    path = root / "audit_v1"
    panel = json.loads((path / "uci_games.json").read_text())
    seeds = json.loads((path / "independent_plan.json").read_text())["seeds"]
    sources = json.loads((path / "uci_receipt.json").read_text())["included"]
    if set(panel) != {k + "-" + str(s) for s in seeds for k in sources}:
        raise ValueError("incomplete panel")
    registry = build_registry()
    result = {}

    def pay(draws):
        return np.mean([v for m, v in draws[3]])

    for k in sources:
        gains = late = harm = 0
        for s in seeds:
            g = panel[k + "-" + str(s)]
            for i in range(6):
                args = (g["validation"], i)
                a, b = choices(*args, 1, "banzhaf_exact", registry)
                v, w = choices(*args, 2, "banzhaf_exact", registry)
                _, c = choices(*args, 2, "banzhaf_exact", registry, True)
                if abs(a - v) > 1e-10:
                    raise ValueError("raw credit")
                late += int(pay(c) > pay(b) + 1e-10)
                if pay(w) > pay(b) + 1e-10:
                    gains += 1
                    harm += int(
                        np.mean([g["test"][m] for m, t in w[3]]) + 1e-10
                        < np.mean([g["test"][m] for m, t in b[3]])
                    )
        result[k] = dict(gains=gains, late=late, harm=harm)
    tests = dict(
        primary=sign([10 * r["gains"] - 18 for r in result.values()]),
        secondary=sign([r["gains"] - r["late"] for r in result.values()]),
    )
    a, b = sorted(tests.values(), key=lambda x: x["p"])
    a["holm"] = min(1.0, 2 * a["p"])
    b["holm"] = max(a["holm"], b["p"])
    return dict(
        tests=tests,
        total={f: sum(x[f] for x in result.values()) for f in ["gains", "late", "harm"]},
        sources=result,
    )


if __name__ == "__main__":
    root = Path(sys.argv[1])
    payload = json.dumps(audit(root), indent=2) + "\n"
    dest = root / "audit_v1/uci_results.json"
    if "--verify" in sys.argv:
        if dest.read_text() != payload:
            raise ValueError("mismatch")
    else:
        dest.write_text(payload)
