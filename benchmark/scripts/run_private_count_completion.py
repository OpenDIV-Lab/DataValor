#!/usr/bin/env python3
import argparse
import json
from pathlib import Path

from datamechbench.private_count_completion import run_private_count

parser = argparse.ArgumentParser(
    description="Matched common-cost private count procurement with native contract distinctions."
)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
print(
    json.dumps(
        run_private_count(args.output, Path(__file__).resolve().parents[2]),
        sort_keys=True,
        indent=2,
    )
)
