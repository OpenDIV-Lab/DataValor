#!/usr/bin/env python3
import json
from pathlib import Path

from datamechbench.feature_market_analysis import build_findings, verify_feature_market

root = Path(__file__).resolve().parents[1]
r = verify_feature_market(root / "outputs/feature_contract_market_v2")
(root / "evidence/feature_contract_market_verification.json").write_text(
    json.dumps(r, indent=2) + "\n"
)
assert r["valid"], r["errors"][:3]
summary = build_findings(
    root / "outputs/feature_contract_market_v2", root / "outputs/feature_contract_findings_v2"
)
print(json.dumps(summary, indent=2))
