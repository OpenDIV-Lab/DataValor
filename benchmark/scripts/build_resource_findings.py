#!/usr/bin/env python3
import argparse
import json
from pathlib import Path

from datamechbench.resource_findings import derive_resource_findings

parser = argparse.ArgumentParser(description="Recompute support-aware resource-study findings.")
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
print(
    json.dumps(
        derive_resource_findings(Path(__file__).resolve().parents[2], args.output),
        sort_keys=True,
        indent=2,
    )
)
