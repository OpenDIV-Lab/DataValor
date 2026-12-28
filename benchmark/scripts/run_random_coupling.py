#!/usr/bin/env python3
import json
from pathlib import Path

from datamechbench.random_coupling import run_coupling_audit

print(
    json.dumps(
        run_coupling_audit(Path(__file__).resolve().parents[1] / "outputs/random_coupling_v1"),
        indent=2,
    )
)
