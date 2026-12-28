#!/usr/bin/env python3
"""Source-level independent-test differences with all split ranges retained."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from datamechbench.resource_artifacts import seal_artifacts

NAMES = {
    "breast_cancer": "Breast cancer",
    "wine": "Wine",
    "iris": "Iris",
    "digits": "Digits",
    "openml-44-spambase": "Spambase",
    "openml-31-credit-g": "Credit",
    "openml-1461-bank-marketing": "Bank",
    "openml-54-vehicle": "Vehicle",
    "openml-151-electricity": "Electricity",
    "openml-1590-adult": "Adult",
    "openml-1480-ilpd": "ILPD",
    "openml-38-sick": "Sick",
    "openml-46-splice": "Splice",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() and any(args.output.iterdir()):
        raise ValueError("use a fresh figure directory")
    args.output.mkdir(parents=True, exist_ok=True)
    summary = json.loads((args.study / "evaluation/summary.json").read_text())
    plt.rcParams.update({"font.size": 11, "pdf.fonttype": 42})
    fig, axes = plt.subplots(1, 2, figsize=(8.6, 4.8), sharex=True, sharey=True)
    for ax, model, title in zip(
        axes, ["logistic", "forest"], ["Logistic regression", "Random forest"]
    ):
        for j, (partition, color, label) in enumerate(
            [
                ("iid", "#1b7295", "Random owners"),
                ("feature_cluster", "#b95d26", "Clustered owners"),
            ]
        ):
            for i, family in enumerate(NAMES):
                row = next(
                    r
                    for r in summary["family_results"]
                    if r["dataset_family"] == family
                    and r["model"] == model
                    and r["partition"] == partition
                )
                y = i + (j - 0.5) * 0.22
                ax.plot(
                    [row["split_min"] * 100, row["split_max"] * 100],
                    [y, y],
                    color=color,
                    linewidth=1.5,
                    alpha=0.75,
                )
                ax.scatter(
                    [row["independent_gap"] * 100],
                    [y],
                    color=color,
                    s=23,
                    label=label if i == 0 else None,
                    zorder=3,
                )
        ax.axvline(0, color=".35", linewidth=1, linestyle="--")
        ax.set_title(title)
        ax.grid(axis="x", alpha=0.2)
        ax.spines[["top", "right"]].set_visible(False)
        ax.set_xlabel("Independent-test accuracy difference (pp)")
        ax.set_yticks(range(len(NAMES)), list(NAMES.values()))
    axes[0].invert_yaxis()
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        frameon=False,
        loc="upper center",
        ncol=2,
        fontsize=10,
        bbox_to_anchor=(0.5, 1.01),
    )
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(args.output / "independent_test_sources.pdf", bbox_inches="tight")
    fig.savefig(args.output / "independent_test_sources.png", bbox_inches="tight", dpi=180)
    plt.close(fig)
    seal_artifacts(args.output, [Path(__file__), args.study / "evaluation/summary.json"])


if __name__ == "__main__":
    main()
