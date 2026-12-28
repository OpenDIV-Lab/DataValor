#!/usr/bin/env python3
"""Run the matched public-data privacy-budget valuation panel."""
import argparse
import json
from pathlib import Path
import yaml
from datamechbench.privacy_budget_study import run_privacy_budget_study

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args()
if args.output.exists() and any(args.output.iterdir()):
    parser.error('Choose an empty output directory to preserve existing evidence.')
root=Path(__file__).resolve().parents[2]
protocol=yaml.safe_load((root/'benchmark/configs/substantive_extension.yaml').read_text())
print(json.dumps(run_privacy_budget_study(protocol,args.output),sort_keys=True,indent=2))
