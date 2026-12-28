#!/usr/bin/env python3
"""Run fresh cross-task market evidence, with separate utility construction cost."""
from pathlib import Path
import argparse
import hashlib
import json
import time
import numpy as np
import yaml
from datamechbench.direct_market_calibration import verify_calibration_artifacts
from datamechbench.task_games import build_task_games
from datamechbench.market_decisions import execute_study
from datamechbench.extension_analysis import extend_analysis
from datamechbench.license_market import run_license_study,replay_license_study

ROOT=Path(__file__).resolve().parents[2]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--pilot',action='store_true')
    args=parser.parse_args();started=time.perf_counter()
    config=ROOT/'benchmark/configs/substantive_extension.yaml'
    protocol=yaml.safe_load(config.read_text())
    source_protocol=yaml.safe_load((ROOT/'benchmark/catalog/dadada_market_calibration.yaml').read_text())
    source_dir=ROOT/'benchmark/data/market_calibration'
    checked=verify_calibration_artifacts(source_dir,source_protocol)
    if not checked['valid']:raise ValueError(checked)
    original=json.loads((source_dir/'dadada_price_profiles.json').read_text())
    profiles={**original,'cohorts':[dict(c) for c in original['cohorts'] if c['cohort_id'] in protocol['cohort_ids']]}
    for c in profiles['cohorts']:
        original_values=sorted(map(float,c['reported_costs'].values()))
        values=np.quantile(original_values,(np.arange(protocol['owner_count'])+.5)/protocol['owner_count'])
        c['reported_costs']={f'o{i}':str(float(v)) for i,v in enumerate(values)}
        c['derived_owner_count']=protocol['owner_count']
    protocol['source_config_sha256']=hashlib.sha256(config.read_bytes()).hexdigest()
    protocol['price_source_sha256']=hashlib.sha256((source_dir/'dadada_price_profiles.json').read_bytes()).hexdigest()
    protocol['execution_scope']='pilot' if args.pilot else 'full'
    if args.pilot:
        protocol['study_id']+='-pilot';profiles['cohorts']=profiles['cohorts'][:1]
        protocol['budget_ratios']=protocol['budget_ratios'][:1]
    games,records=build_task_games(protocol,ROOT,args.pilot)
    result=execute_study(games,profiles,protocol,args.output)
    (args.output/'task_inventory.json').write_text(json.dumps(records,indent=2,sort_keys=True)+'\n')
    added=extend_analysis(args.output,games,records,profiles,protocol)
    license_summary=run_license_study(games,records,profiles,protocol,args.output/'licensing')
    replay=replay_license_study(args.output/'licensing')
    if not replay['valid']:raise ValueError(replay)
    summary={**result,**added,'license_cases':license_summary['case_count'],
             'license_outcomes':license_summary['outcome_count'],
             'elapsed_seconds':time.perf_counter()-started}
    (args.output/'extension_summary.json').write_text(json.dumps(summary,indent=2,sort_keys=True)+'\n')
    import sklearn,sys
    files=[config,Path(__file__),*(ROOT/'benchmark/src/datamechbench'/name for name in
            ['task_games.py','extension_analysis.py','license_market.py','market_decisions.py'])]
    provenance={'source_hashes':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
                'python':sys.version,'sklearn':sklearn.__version__,'numpy':np.__version__}
    (args.output/'extension_provenance.json').write_text(json.dumps(provenance,indent=2,sort_keys=True)+'\n')
    inventory={str(p.relative_to(args.output)):hashlib.sha256(p.read_bytes()).hexdigest()
               for p in sorted(args.output.rglob('*')) if p.is_file() and p.name!='extension_manifest.json'}
    (args.output/'extension_manifest.json').write_text(json.dumps(inventory,sort_keys=True,indent=2)+'\n')
    print(json.dumps(summary,indent=2,sort_keys=True))


if __name__=='__main__':main()
