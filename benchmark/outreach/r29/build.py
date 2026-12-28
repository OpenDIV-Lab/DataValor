"""Build an offline, selectable ledger and leave-one-task-out audit from the release."""

import json
import sys
from argparse import ArgumentParser
from math import comb
from pathlib import Path

here = Path(__file__).resolve().parent
p = ArgumentParser()
p.add_argument("package", type=Path)
root = p.parse_args().package.resolve()
repo = (root / "benchmark/scripts").is_dir()
code = root / "benchmark" if repo else root / "code/benchmark"
studies = code / "outputs" if repo else root / "studies"
sys.path[:0] = [
    str(code / "scripts"),
    str(code / "src"),
    str(root / ("src" if repo else "code/src")),
]
from overlap_trial import expand, market, np, read, run_case  # noqa: E402

folder = studies / "audit_v1"
plan, games = read(studies)
names = {
    k: v["url"].split("/")[-1].removesuffix(".zip").replace("+", " ")
    for k, v in json.loads((folder / "uci_receipt.json").read_text())["included"].items()
}
frozen = json.loads((folder / "overlap_results.json").read_text())
settle = market(json.loads((code / "configs/linked_v1.json").read_text()))
out = {}


def compress(table, i, rule, n):
    a, b = run_case(table, i, rule, False, n, settle)
    return a, [
        b["score_numerators"],
        b["denominator"],
        [[r["mask"], r["validation"], r["test"], r["sales"], r["losses"]] for r in b["outcomes"]],
    ]


counts = {}
for key, g in games.items():
    src = key.split("-")[0]
    for i in range(8):
        for rule in ["banzhaf", "shapley"]:
            baseline, left = compress(np.array(g["base"]), i, rule, g["n"])
            for q in plan["overlap_percent"]:
                after, right = compress(expand(g, i, q), i, rule, g["n"])
                count = counts.setdefault((src, rule, q), [0, 0, 0])
                gain = after["receipt"] > baseline["receipt"]
                drop = after["accuracy"] < baseline["accuracy"]
                count[0] += gain
                count[1] += gain and drop
                count[2] += gain and drop and after["losses"] > baseline["losses"]
                out[f"{key}-{i}-{rule}-{q}"] = [g["n"], left, right]
for (src, rule, q), row in counts.items():
    ref = frozen["blocks"][f"{rule}_{q}_fixed"][src]
    if row != [round(ref[m] * 24) for m in ["gain", "gain_with_test_drop", "gain_with_both"]]:
        raise ValueError((src, rule, q))
diff = {src: counts[src, "banzhaf", 50][0] - counts[src, "shapley", 50][0] for src in names}


def stats(omit):
    vals = [v for k, v in diff.items() if k != omit]
    n = sum(v != 0 for v in vals)
    w = sum(v > 0 for v in vals)
    return dict(
        pp=100 * sum(vals) / (24 * len(vals)),
        p=min(1, 2 * sum(comb(n, j) for j in range(min(w, n - w) + 1)) / 2**n),
    )


all_tasks = stats(None)
if (
    all_tasks["p"] != frozen["primary"]["p"]
    or abs(all_tasks["pp"] - frozen["primary"]["effect"]) > 1e-10
):
    raise ValueError("primary")
result = dict(
    all_tasks=all_tasks,
    omit={k: stats(k) for k in names},
    by_source={k: [counts[k, r, 50] for r in ["banzhaf", "shapley"]] for k in names},
    cases=len(out),
)
(here / "sensitivity.json").write_text(json.dumps(result, indent=2) + "\n")
print(len(out), len(counts))
(here / "index.html").write_text(
    (here / "template.html")
    .read_text()
    .replace(
        "/*DATA*/", json.dumps([out, names, result], separators=(",", ":")).replace("<", "\\u003c")
    )
)
