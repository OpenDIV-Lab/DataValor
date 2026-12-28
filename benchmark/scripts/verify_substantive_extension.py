#!/usr/bin/env python3
"""Verify frozen extension outcomes without changing evidence or fitting models."""
import argparse
import json
from pathlib import Path
from datamechbench.extension_verification import verify_extension, verify_privacy

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--market',type=Path,required=True)
parser.add_argument('--privacy',type=Path,required=True)
args=parser.parse_args()
result={'market':verify_extension(args.market),'privacy':verify_privacy(args.privacy)}
print(json.dumps(result,sort_keys=True,indent=2))
raise SystemExit(0 if all(r['valid'] for r in result.values()) else 1)
