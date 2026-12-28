#!/usr/bin/env python3
"""Replay a frozen historical wave from safe case snapshots and original rows."""

import argparse
import json
from pathlib import Path

from datamechbench.historical_replay import verify_historical

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("--wave", type=Path, required=True)
p.add_argument("--refit", action="store_true")
p.add_argument("--report", type=Path)
a = p.parse_args()
r = verify_historical(a.wave, refit=a.refit)
s = json.dumps(r, sort_keys=True, indent=2) + "\n"
if a.report:
    a.report.parent.mkdir(parents=True, exist_ok=True)
    a.report.write_text(s)
print(s)
raise SystemExit(0 if r["valid"] else 1)
