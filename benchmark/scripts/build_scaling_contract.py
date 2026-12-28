#!/usr/bin/env python3
"""Run the frozen track-native resource scaling ladder."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from datamechbench.scaling_contract import write_scaling_audit

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--catalog",
        type=Path,
        default=ROOT / "benchmark/catalog/scaling_ladder.yaml",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "benchmark/reproduction/scaling_audit.json",
    )
    args = parser.parse_args()
    payload = write_scaling_audit(args.catalog, args.output)
    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if payload["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
