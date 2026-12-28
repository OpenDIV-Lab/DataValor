#!/usr/bin/env python3
import argparse
import json
from pathlib import Path

import yaml
from datamechbench.scale_frontier import run_scale_study

parser = argparse.ArgumentParser(
    description="Fresh data-backed coverage and resource scaling study."
)
parser.add_argument("--output", type=Path, required=True)
parser.add_argument("--pilot", action="store_true")
args = parser.parse_args()
root = Path(__file__).resolve().parents[2]
protocol = yaml.safe_load((root / "benchmark/configs/resource_completion.yaml").read_text())
print(
    json.dumps(run_scale_study(protocol, root, args.output, args.pilot), sort_keys=True, indent=2)
)
