#!/usr/bin/env python3
import argparse
import json
from pathlib import Path

from datamechbench.dam_bridge import build_public_bridge

parser = argparse.ArgumentParser(
    description="Check published DAM offers against pinned author pricing code."
)
parser.add_argument("--archive", type=Path, required=True)
parser.add_argument("--receipt", type=Path, required=True)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
print(
    json.dumps(
        build_public_bridge(
            args.archive, args.receipt, Path(__file__).resolve().parents[2], args.output
        ),
        indent=2,
        sort_keys=True,
    )
)
