#!/usr/bin/env python3
import argparse
import json
from pathlib import Path

from datamechbench.fresh_confirmation import run_fresh

parser = argparse.ArgumentParser(
    description="Run the frozen fresh-task confirmation without changing its hypotheses."
)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
print(
    json.dumps(
        run_fresh(Path(__file__).resolve().parents[2], args.output), sort_keys=True, indent=2
    )
)
