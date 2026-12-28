#!/usr/bin/env python3
"""Run or independently regenerate the direct-market procurement extension."""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path

import yaml

from datamechbench.heldout_sources import build_owner_dataset_from_arff
from datamechbench.direct_market_calibration import verify_calibration_artifacts
from datamechbench.direct_market_transfer import OPENML_FILES
from datamechbench.market_decisions import execute_study, freeze_games, verify_study

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=ROOT/'benchmark/configs/direct_market_decisions.yaml')
    parser.add_argument('--data-root', type=Path, default=ROOT)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--verify', action='store_true')
    parser.add_argument('--pilot', action='store_true', help='one dataset, cohort, budget; separate output')
    args = parser.parse_args()
    if args.verify:
        result = verify_study(args.output)
        print(json.dumps(result, sort_keys=True, indent=2))
        return 0 if result['valid'] else 1
    started = time.perf_counter()
    protocol = yaml.safe_load(args.config.read_text())
    source_config = ROOT/'benchmark/configs/heldout_confirmatory.yaml'
    original = yaml.safe_load(source_config.read_text())
    profiles_path = args.data_root/'benchmark/data/market_calibration/dadada_price_profiles.json'
    calibration_protocol = yaml.safe_load((ROOT/'benchmark/catalog/dadada_market_calibration.yaml').read_text())
    calibration = verify_calibration_artifacts(profiles_path.parent, calibration_protocol)
    if not calibration['valid']:
        raise ValueError(f'calibration evidence failed:{calibration["errors"]}')
    profiles = json.loads(profiles_path.read_text())
    sources = original['sources']['valuation']
    if args.pilot:
        protocol['study_id'] += '-pilot'
        protocol['budget_ratios'] = protocol['budget_ratios'][:1]
        profiles['cohorts'] = profiles['cohorts'][:1]
        sources = sources[:1]
    games = {}
    bindings = {'protocol': {'sha256': hashlib.sha256(args.config.read_bytes()).hexdigest()},
                'price_profiles': {'sha256': hashlib.sha256(profiles_path.read_bytes()).hexdigest()},
                'source_config': {'sha256': hashlib.sha256(source_config.read_bytes()).hexdigest()}}
    for source in sources:
        filename, target = OPENML_FILES[int(source['openml_id'])]
        path = args.data_root/'benchmark/data/heldout/raw/openml'/filename
        if hashlib.md5(path.read_bytes(), usedforsecurity=False).hexdigest() != source['expected_md5']:
            raise ValueError(f'source hash mismatch:{filename}')
        bindings[source['source_id']] = {'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
        games[source['source_id']] = build_owner_dataset_from_arff(
            path, dataset_id=source['source_id'], target_attribute=target,
            seed=int(original['transformations']['valuation']['split_seed']),
            maximum_rows=int(original['transformations']['valuation']['maximum_rows']))
    protocol['source_bindings'] = bindings
    protocol['execution_scope'] = 'pilot' if args.pilot else 'full'
    protocol['implementation_sha256'] = hashlib.sha256(
        (ROOT/'benchmark/src/datamechbench/market_decisions.py').read_bytes()).hexdigest()
    source_files = [Path(__file__).resolve(),
                    *(ROOT/'benchmark/src/datamechbench'/name for name in (
                        'market_decisions.py', 'runner.py', 'models.py', 'metrics.py',
                        'outcomes.py', 'direct_market_transfer.py', 'heldout_sources.py',
                        'methods/procurement.py', 'methods/procurement_truthful.py'))]
    protocol['implementation_bindings'] = {
        str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in source_files}
    frozen = freeze_games(games)
    result = execute_study(frozen, profiles, protocol, args.output)
    print(json.dumps({**result, 'elapsed_seconds': time.perf_counter()-started}, sort_keys=True, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
