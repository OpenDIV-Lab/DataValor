#!/usr/bin/env python3
"""Recompute the original six contrasts per wave under their frozen label rule."""
import json
from pathlib import Path
from dataclasses import asdict
import yaml
from datamechbench.confirmatory import ContrastSpec,analyze_confirmatory_contrasts
from datamechbench.report import load_jsonl_results
root=Path(__file__).resolve().parents[1];checks={}
for wave in ['kdd_heldout_confirmatory','kdd_heldout_replication_v2']:
 out=root/'outputs'/wave;config=yaml.safe_load((out/'source_config.yaml').read_text());specs=tuple(ContrastSpec(**s) for s in config['contrasts']);actual=json.loads(json.dumps([asdict(c) for c in analyze_confirmatory_contrasts(load_jsonl_results(out/'raw_results.jsonl'),specs,decision_rule='legacy_interval')]))
 saved=json.loads((out/'confirmatory_contrasts.json').read_text());checks[wave]=dict(valid=actual==saved,contrast_count=len(actual),decision_rule='legacy_interval',adjusted_p_values=[r['holm_adjusted_p_value'] for r in actual])
result=dict(valid=all(v['valid'] for v in checks.values()),waves=checks,scope='Historical exact contrast/bootstrap/sign/Holm replay. Interval-only historical labels are retained; no original contrast becomes conventionally significant.')
(root/'evidence/historical_contrast_replay.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2));raise SystemExit(0 if result['valid'] else 1)
