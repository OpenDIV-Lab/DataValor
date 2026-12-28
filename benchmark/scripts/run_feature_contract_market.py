#!/usr/bin/env python3
import argparse
import json
from pathlib import Path

from datamechbench.feature_contract_market import run_feature_market

root = Path(__file__).resolve().parents[2]
p = argparse.ArgumentParser()
p.add_argument("--output", type=Path, default=root / "benchmark/outputs/feature_contract_market_v2")
p.add_argument(
    "--config", type=Path, default=root / "benchmark/configs/feature_contract_market.yaml"
)
p.add_argument("--freeze-record", type=Path)
a = p.parse_args()
print(
    json.dumps(
        run_feature_market(a.config, a.output, root, freeze_record_path=a.freeze_record),
        indent=2,
    )
)
