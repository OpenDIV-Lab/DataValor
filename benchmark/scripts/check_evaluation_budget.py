#!/usr/bin/env python3
"""Validate the public selection and compute-budget contract."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from datamechbench.evaluation_budget import (
    DEFAULT_EVALUATION_BUDGET,
    DEFAULT_EVALUATION_LEDGER,
    load_evaluation_budget,
    validate_evaluation_budget,
    validate_evaluation_ledger,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_EVALUATION_BUDGET)
    parser.add_argument("--ledger", type=Path, default=DEFAULT_EVALUATION_LEDGER)
    args = parser.parse_args()
    summary = validate_evaluation_budget(load_evaluation_budget(args.catalog))
    summary["ledger"] = validate_evaluation_ledger(args.ledger, contract=load_evaluation_budget(args.catalog))
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
