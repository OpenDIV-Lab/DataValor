from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import csv
import hashlib
import json

import matplotlib.pyplot as plt

root = Path(__file__).resolve().parents[1]
out = root / "outputs/resource_figures_v1"
out.mkdir(exist_ok=True)
paths = [
    root / "outputs/data_backed_scale_v1/outcomes.jsonl",
    root / "outputs/resource_findings_v1/findings.json",
    root / "outputs/resource_findings_v1/private_count_clipped_frontier.csv",
    root / "outputs/fresh_task_confirmation_v1/confirmatory_findings.json",
]
rows = [json.loads(line) for line in paths[0].read_text().splitlines()]
fig, axes = plt.subplots(2, 2, figsize=(10.8, 6.4), layout="constrained")
colors = ["#2e7d6f", "#d29436", "#9d4d57"]
ax = axes[0, 0]
ns = [8, 32, 128]
bottom = [0] * 3
for status, col, label in zip(
    ["completed", "query_exhausted", "size_excluded"],
    colors,
    ["Completed", "Query cap reached", "Size excluded"],
):
    vals = [sum(r["owners"] == n and r["status"] == status for r in rows) for n in ns]
    ax.bar(list(map(str, ns)), vals, bottom=bottom, color=col, label=label)
    bottom = [x + y for x, y in zip(bottom, vals)]
ax.set(
    xlabel="Owners", ylabel="Recorded execution rows", title="(a) Completion under 1,024-query cap"
)
ax.legend(fontsize=8)
f = json.loads(paths[1].read_text())
data = f["acquisition_variant_changes_by_family"]
ax = axes[0, 1]
fams = ["openml-1461-bank-marketing", "openml-31-credit-g", "openml-44-spambase"]
v = [data[k]["mean_task_utility_change"] for k in fams]
ax.bar(["bank", "credit", "spambase"], v, color=["#9d4d57", "#2e7d6f", "#557ca3"])
ax.axhline(0, color="black", lw=0.6)
ax.set(ylabel="Held-out accuracy difference", title="(b) Refreshed minus source loss variant")
ax.text(
    0.03,
    0.95,
    "12 paired cells/family; descriptive\nDiabetes: +0.001019 in regression unit",
    va="top",
    transform=ax.transAxes,
    fontsize=8,
)
ax = axes[1, 0]
priv = list(csv.DictReader(paths[2].open()))
for m, label, col in [
    ("fairquery_fixed_budget", "FairQuery", "#2e7d6f"),
    ("single_minded_count_pe", "SMQ count (expected budget)", "#9d4d57"),
    ("fixed_posted_count", "Fixed posted", "#557ca3"),
]:
    rr = sorted(
        [
            r
            for r in priv
            if r["owners"] == "128" and r["prevalence"] == "0.5" and r["method_id"] == m
        ],
        key=lambda r: float(r["budget_fraction"]),
    )
    ax.plot(
        [float(r["budget_fraction"]) for r in rr],
        [float(r["clipped_normalized_rmse"]) for r in rr],
        "o-",
        label=label,
        color=col,
    )
ax.set(
    xlabel="Budget / owners",
    ylabel="Clipped count RMSE / owners",
    title="(c) 128 bits, prevalence 0.5",
)
ax.legend(fontsize=8)
ax = axes[1, 1]
fresh = json.loads(paths[3].read_text())["contrasts"][0]
names = list(fresh["family_differences"])
vals = list(fresh["family_differences"].values())
ax.barh([n.split("-", 2)[-1] for n in names], vals, color="#557ca3")
ax.set(xlabel="Reduction in target failure fraction", title="(d) New-task screening effects")
ax.text(
    0.98,
    0.95,
    "8-family mean: 0.09375\n95% CI [0, 0.21875]; Holm p=1",
    ha="right",
    va="top",
    transform=ax.transAxes,
    fontsize=8,
)
for ax in axes.flat:
    ax.spines[["top", "right"]].set_visible(False)
    ax.tick_params(labelsize=8)
    ax.title.set_fontsize(10)
    ax.xaxis.label.set_size(9)
    ax.yaxis.label.set_size(9)
for ext in ["pdf", "png"]:
    fig.savefig(out / f"figure_resource_evidence.{ext}", dpi=190)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


manifest = dict(
    inputs={str(p.relative_to(root)): sha(p) for p in paths},
    outputs={p.name: sha(p) for p in out.glob("figure_resource_evidence.*")},
    scope="Descriptive panels with separate units and contracts; no cross-lane ranking or additional hypothesis tests.",
)
(out / "figure_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
