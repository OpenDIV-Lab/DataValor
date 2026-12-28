"""Replication across seller portfolios using the r31 evaluator."""

import gzip
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from overlap_trial import expand, market, run_case

here = Path(__file__).resolve().parent
root = Path(sys.argv[1])
data = json.loads(gzip.decompress((here / "partitions.json.gz").read_bytes()))
code = root / "benchmark" if (root / "benchmark/scripts").is_dir() else root / "code/benchmark"
studies = code / "outputs" if code == root / "benchmark" else root / "studies"
cfg = json.loads((code / "configs/linked_v1.json").read_text())
original = json.loads((studies / "audit_v1/overlap_results.json").read_text())
settle = market(cfg)
rows = defaultdict(lambda: defaultdict(Counter))
for case, g in data.items():
    src, seed, cap, design = case.split("-")
    for i in range(8):
        v = expand(g, i, 50)
        for rule in ["banzhaf", "shapley"]:
            args = (i, rule, False, g["n"], settle)
            x, _ = run_case(np.asarray(g["base"]), *args)
            y, _ = run_case(v, *args)
            delta = y["receipt"] - x["receipt"]
            rows[f"{cap}-{design}-{rule}"][src].update(
                n=1,
                larger=int(g["n"] > 480),
                gain=int(delta > 0),
                loss=int(delta < 0),
                both=y["double"],
                change=delta,
                drop=int(delta > 0 and y["accuracy"] < x["accuracy"]),
                triple=int(
                    delta > 0 and y["accuracy"] < x["accuracy"] and y["losses"] > x["losses"]
                ),
            )


def convert(v):
    return {
        k: round(float(x), 9) if k != "change" else round(float(x / v["n"]), 9)
        for k, x in v.items()
    }


out = {}
for key, by in rows.items():
    if len(by) != 18 or any(x["n"] != 24 for x in by.values()):
        raise ValueError("incomplete")
    total = Counter()
    for src, v in by.items():
        total.update(v)
        if "cyclic" in key:
            ref = original["blocks"][key.split("-")[-1] + "_50_fixed"][src]
            if (
                abs(ref["gain"] - v["gain"] / 24) > 1e-10
                or abs(ref["gain_with_both"] - v["triple"] / 24) > 1e-10
            ):
                raise ValueError("baseline")
    out[key] = dict(summary=convert(total), tasks={s: convert(t) for s, t in by.items()})
    print(key, out[key]["summary"])
if len(out) != 10:
    raise ValueError("designs")
path = here / "summary.json"
if path.exists():
    if json.loads(path.read_text()) != out:
        raise ValueError("drift")
else:
    path.write_text(json.dumps(out, indent=2) + "\n")
