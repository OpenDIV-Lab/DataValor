"""Offline replay of the nested purchase and payment results, including mask checks."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from protection_frontier import analyze as payments
from transfer_panel import analyze as nested


def verify(studies):
    expected = studies / "transfer_checks_v1"
    with TemporaryDirectory() as tmp:
        plan = Path(tmp) / "plans.jsonl"
        result = payments(studies / "independent_holdout_v1", plan)
        if plan.read_bytes() != (expected / "plans.jsonl").read_bytes():
            raise ValueError("payment protection masks do not match")
    if result != json.loads((expected / "protection.json").read_text()):
        raise ValueError("payment results differ")
    values = nested(studies)
    if json.loads(json.dumps(values)) != json.loads((expected / "transfer.json").read_text()):
        raise ValueError("nested comparison differs")
    print(
        "Training rows | Lowest price | Rows per dollar | Max rows | Coverage | Gap | Leave-one-source-out range"
    )
    for n, r in values.items():
        gaps = list(r["both_density_sources"].values())
        omitted = [(sum(gaps) - x) / (len(gaps) - 1) for x in gaps]
        print(
            n,
            *[round(r[k], 2) for k in ("cheap", "density", "volume", "cover", "both_density")],
            f"[{min(omitted):.2f}, {max(omitted):.2f}]",
            sep=" | ",
        )
    print("Protection policy | Refusal (%) | Accuracy (%)")
    for name, r in result.items():
        if name.endswith("-tight"):
            print(name, round(r["refusal"], 2), round(r["accuracy"], 2), sep=" | ")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("studies", type=Path)
    verify(parser.parse_args().studies)
