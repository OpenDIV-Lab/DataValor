#!/usr/bin/env python3
"""Build the method-complete reference-outcome metamorphic audit."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from datamechbench.metamorphic import write_metamorphic_audit

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--results",
        type=Path,
        default=ROOT / "benchmark/reproduction/reference_run/raw_results.jsonl",
    )
    parser.add_argument(
        "--suite",
        type=Path,
        default=ROOT / "benchmark/catalog/headline_suite.yaml",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "benchmark/reproduction/metamorphic_audit.json",
    )
    args = parser.parse_args()
    payload = write_metamorphic_audit(
        args.results, args.output, suite_path=args.suite
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if payload["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
