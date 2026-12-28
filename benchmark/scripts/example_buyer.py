"""Add a deterministic buyer to the frozen panel, then optionally evaluate its deliveries."""

import argparse
import json
from decimal import Decimal
from pathlib import Path

from contrast_plan import DEFAULT_PANEL, plan, score, validate_cash

NAME = "largest_bundle_bonus"


def buy(sizes, asks, budget):
    """Only these three public inputs enter the new method."""
    order = sorted(range(len(asks)), key=lambda j: (-Decimal(sizes[j]) / asks[j], j))
    paid = {}
    for j in order:
        if (sum(paid.values(), Decimal(0)) + asks[j]) * Decimal("1.1") <= budget:
            paid[j] = asks[j]
    if paid:
        largest = max(paid, key=lambda j: (sizes[j], -j))
        paid[largest] += sum(paid.values()) / 10
    return paid


def run(inputs, destination, study=None):
    cfg = json.loads(DEFAULT_PANEL.read_text())
    cfg["methods"] = {NAME: None}
    destination.mkdir(parents=True, exist_ok=False)
    panel = destination / "panel.json"
    panel.write_text(json.dumps(cfg, indent=2))
    sizes = {
        p.stem: json.loads(p.read_text())["sizes"]
        for p in sorted((inputs / "selection/games").glob("*.json"))
    }
    plans = list(map(json.loads, (inputs / "selection/plans.jsonl").read_text().splitlines()))
    example = None
    for b in cfg["budgets"]:
        with (destination / f"payments-{b}.jsonl").open("w") as stream:
            for p in plans:
                if round(100 * p["budget_ratio"]) != b:
                    continue
                asks = list(map(Decimal, p["costs"]))
                paid = buy(sizes[p["bank_id"]], asks, Decimal(p["budget"]))
                receipt = dict(
                    case=p["case_id"],
                    bank=p["bank_id"],
                    method=NAME,
                    seed=13,
                    mask=sum(1 << j for j in paid),
                    sellers=len(paid),
                    receipts={f"o{j}": str(v) for j, v in paid.items()},
                )
                validate_cash(receipt, p)
                receipt["qualified"] = True
                print(json.dumps(receipt, sort_keys=True), file=stream)
                if example is None and len(paid) > 1:
                    hit = sorted(paid)[:2]
                    original = receipt["mask"]
                    for j in hit:
                        if paid[j] < asks[j] * Decimal("1.1"):
                            original &= ~(1 << j)
                    example = dict(
                        receipt=receipt,
                        asks=p["costs"],
                        affected=hit,
                        delivered=original,
                        proportional=receipt["mask"],
                    )
    result = plan(inputs, destination, config_path=panel)
    (destination / "requests.json").write_text(json.dumps(result, indent=2))
    summary = {
        "purchases": len(plans),
        "queries": result["needed_nonempty"],
        "switch_percent": {k: v["switch"] for k, v in result["comparisons"].items()},
        "example": example,
    }
    if study:
        summary["gap_pp"] = score(result, study)
        for name in ["delivered", "proportional"]:
            bank = example["receipt"]["bank"]
            example[name + "_accuracy"] = (
                sum(
                    json.loads(
                        (
                            study
                            / "evaluation/games"
                            / (bank.replace("--forest", "--" + model) + ".json")
                        ).read_text()
                    )["test_utility"][example[name]]
                    for model in ("forest", "logistic")
                )
                / 2
            )
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--study", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.inputs, args.destination, args.study), indent=2))
