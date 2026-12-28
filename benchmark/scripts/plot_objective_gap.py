#!/usr/bin/env python3
"""Render family-level split ranges from the frozen objective-gap analysis."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from datamechbench.resource_artifacts import seal_artifacts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() and any(args.output.iterdir()):
        raise ValueError("use a new output directory")
    args.output.mkdir(parents=True, exist_ok=True)
    summary = json.loads((args.study / "summary.json").read_text())
    names = {"openml-31-credit-g": "Credit", "openml-1461-bank-marketing": "Bank",
             "openml-1590-adult": "Adult", "openml-44-spambase": "Spambase"}
    plt.rcParams.update({"font.size": 10, "pdf.fonttype": 42})
    fig, axes = plt.subplots(1, 2, figsize=(8.5, 3.1), sharex=True, sharey=True)
    for ax, partition, title in zip(axes, ["iid", "feature_cluster"], ["Random owner groups", "Feature-cluster owner groups"]):
        for j, (representation, color) in enumerate([("ordinal", "#1b7295"), ("onehot", "#b95d26")]):
            for i, family in enumerate(names):
                records = [r for r in summary["split_family_results"] if r["dataset_family"] == family
                           and r["partition"] == partition and r["representation"] == representation]
                values = [100 * r["objective_gap"] for r in records]
                center = sum(values) / len(values)
                y = i + (j - .5) * .22
                ax.plot([min(values), max(values)], [y, y], color=color, linewidth=2)
                ax.scatter(values, [y] * len(values), color=color, s=20, alpha=.85,
                           label=representation if i == 0 else None, zorder=3)
                ax.scatter([center], [y], marker="|", color="black", s=85, zorder=4)
        ax.set_title(title)
        ax.set_yticks(range(len(names)), list(names.values()))
        ax.set_xlabel("Task accuracy gap (percentage points)")
        ax.axvline(0, color=".6", linewidth=.8)
        ax.grid(axis="x", alpha=.2)
        ax.set_xlim(-.3, 9)
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].invert_yaxis()
    axes[1].legend(frameon=False, loc="lower right")
    fig.tight_layout()
    fig.savefig(args.output / "objective_gap_stability.pdf", bbox_inches="tight")
    fig.savefig(args.output / "objective_gap_stability.png", dpi=180, bbox_inches="tight")
    plt.close(fig)
    seal_artifacts(args.output, [Path(__file__), args.study / "summary.json"])


if __name__ == "__main__":
    main()
