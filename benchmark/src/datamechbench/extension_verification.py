"""Read-only checks of saved extension outcomes and their derived summaries."""
from __future__ import annotations

import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from statistics import fmean

from .license_market import audit_allocation, replay_license_study, LicenseCase
from .market_decisions import FrozenOwnerGame, case_method_rows, make_cases, verify_study, analyze_decisions
from .metrics import evaluate_valuation_metrics
from .outcomes import parse_outcome
from .reference_evaluation import audit_reference_results
from .report import load_jsonl_results
from .runner import build_registry
from .settings.valuation import make_valuation_contribution_cases


def check_inventory(output: Path, name: str, required: set[str]) -> list:
    manifest=json.loads((output/name).read_text());errors=[]
    if not required <= set(manifest):errors.append('incomplete_inventory')
    actual={str(p.relative_to(output)) for p in output.rglob('*') if p.is_file() and p.name!=name}
    if actual!=set(manifest):errors.append('extra_or_missing_files')
    for relative,digest in manifest.items():
        path=Path(relative)
        if path.is_absolute() or '..' in path.parts or not (output/path).is_file():
            errors.append(('unsafe_or_missing',relative));continue
        if hashlib.sha256((output/path).read_bytes()).hexdigest()!=digest:errors.append(('hash',relative))
    return errors


def verify_extension(output: Path) -> dict:
    required={'task_inventory.json','dataset_transfer.json','quality_cost.csv',
              'licensing/cases.jsonl','licensing/outcomes.jsonl','licensing/summary.json',
              'extension_summary.json','extension_provenance.json','manifest.json'}
    errors=check_inventory(output,'extension_manifest.json',required)
    if errors:return dict(valid=False,errors=errors)
    base=verify_study(output)
    if not base['valid']:errors.append(('base',base['errors']))
    protocol=json.loads((output/'protocol.json').read_text())
    profiles=json.loads((output/'price_profiles.json').read_text())
    records=json.loads((output/'task_inventory.json').read_text())
    games={k:FrozenOwnerGame(v['dataset_id'],tuple(v['owner_ids']),v['utility_table'],v['test_table'])
           for k,v in json.loads((output/'games.json').read_text()).items()}
    expected={(family,seed,partition,model) for family in protocol['dataset_families']
              for seed in protocol['split_seeds'] for partition in protocol['owner_partitions'] for model in protocol['models']}
    observed={(r['dataset_family'],r['split_seed'],r['partition'],r['model']) for r in records}
    if expected!=observed or len(records)!=len(expected):errors.append('task_grid_inventory')
    for r in records:
        sets=[set(r[k]) for k in ('train_indices','validation_indices','test_indices')]
        if any(a&b for i,a in enumerate(sets) for b in sets[i+1:]):errors.append((r['game_id'],'split_overlap'))
        rows=[i for group in r['owner_rows'].values() for i in group]
        if sorted(rows)!=list(range(len(sets[0]))):errors.append((r['game_id'],'owner_partition'))
    full=load_jsonl_results(output/'raw_results.jsonl')
    full_cases=make_cases(games,profiles,protocol)
    registry=build_registry()
    def inventory(results,cases,methods):
        wanted={(c.case_id,m,s) for c in cases for m in methods
                for s in (protocol['seeds'] if registry.create(m).spec.stochastic else protocol['seeds'][:1])}
        actual=[(r.case_id,r.method_id,r.seed) for r in results]
        return len(actual)==len(wanted) and set(actual)==wanted
    if not inventory(full,full_cases,[*protocol['methods'],protocol['oracle']]):errors.append('full_run_inventory')
    transfer_rows=case_method_rows(full,full_cases,games,protocol)
    indexed={r['game_id']:r for r in records}
    for row in transfer_rows:
        row['platform']=indexed[row['dataset_id']]['dataset_family']
        # The saved analysis intentionally consumes CSV. Preserve its public
        # string representation of the budget label when replaying JSON.
        row['budget_ratio']=str(row['budget_ratio'])
    transfer=analyze_decisions(transfer_rows,tolerance=protocol['practical_tie_tolerance'])
    transfer['unit_kind']='dataset_family'
    transfer['interpretation']='Overlapping leave-one-dataset-family-out folds; seeds, models and partitions are nested, not independent markets.'
    saved=json.loads((output/'dataset_transfer.json').read_text())
    if any(saved.get(k)!=v for k,v in transfer.items()):errors.append('dataset_transfer_replay')
    slice_cases=make_cases(games,{**profiles,'cohorts':profiles['cohorts'][:1]},
                           {**protocol,'budget_ratios':[.4],'cost_utility_alignments':['permuted']})
    cost_saved=list(csv.DictReader((output/'quality_cost.csv').open()));cap_failures=Counter();metric_count=0
    for cap in protocol['query_caps']:
        results=load_jsonl_results(output/f'query_cap_{cap}_raw.jsonl')
        if not inventory(results,slice_cases,[*protocol['methods'],protocol['oracle']]):errors.append(('cap_inventory',cap))
        audit=audit_reference_results(results,cases={'procurement':slice_cases})
        if not audit.passed:errors.append(('cap_metrics',cap))
        for r in results:
            if r.method_id==protocol['oracle']:continue
            if r.status!='completed':
                if 'utility query cap' not in (r.error or ''):errors.append(('unexpected_failure',r.method_id,r.error))
                cap_failures[cap]+=1
            elif r.outcome['diagnostics']['resource_usage']['utility_oracle_calls']>cap:
                errors.append(('cap_exceeded',cap,r.method_id))
        summarized=case_method_rows(results,slice_cases,games,protocol)
        for row in [r for r in cost_saved if int(r['query_cap'])==cap]:
            observed=[r for r in summarized if r['method_id']==row['method_id']]
            valid=[r for r in observed if r['qualified'] and r['mean_oracle_ratio'] is not None]
            values=dict(case_count=len(observed),completed_cases=sum(r['complete'] for r in observed),qualified_cases=len(valid),
                        mean_qualified_ratio=fmean(r['mean_oracle_ratio'] for r in valid) if valid else None,
                        mean_test_utility=fmean(r['test_utility'] for r in valid) if valid else None,
                        max_native_calls=max((r.outcome['diagnostics']['resource_usage']['utility_oracle_calls']
                                              for r in results if r.method_id==row['method_id'] and r.status=='completed'),default=None))
            for key,value in values.items():
                if (row[key]=='' if value is None else math.isclose(float(row[key]),value,abs_tol=1e-12)) is False:
                    errors.append(('cost_summary',cap,row['method_id'],key))
                metric_count+=1
    license_result=replay_license_study(output/'licensing')
    if not license_result['valid']:errors.append(('license_audit',license_result['errors']))
    cases={r['case_id']:LicenseCase(**r) for r in map(json.loads,(output/'licensing/cases.jsonl').open())}
    license_rows=list(map(json.loads,(output/'licensing/outcomes.jsonl').open()))
    for row in license_rows:
        denominator=row['oracle_utility'];value=row['incremental_utility']
        expected_ratio=value/denominator if denominator>1e-12 else None
        if row['utility_ratio']!=expected_ratio:errors.append(('license_ratio',row['case_id']))
        if audit_allocation(cases[row['case_id']],row['allocation'])['valid']!=row['valid']:errors.append('license_validity')
    summary=json.loads((output/'licensing/summary.json').read_text())
    for method,stored in summary['methods'].items():
        rs=[r for r in license_rows if r['method_id']==method];valid=[r for r in rs if r['valid'] and r['utility_ratio'] is not None]
        checks=dict(case_count=len(rs),invalid_count=sum(not r['valid'] for r in rs),valid_ratio_cases=len(valid),
                    mean_valid_ratio=fmean(r['utility_ratio'] for r in valid) if valid else None)
        if any(stored[k]!=v for k,v in checks.items()):errors.append(('license_summary',method))
    return dict(valid=not errors,errors=errors,base_run_count=len(full),task_game_count=len(records),
                cost_summary_values_replayed=metric_count,query_cap_failed_runs=dict(cap_failures),
                license_outcomes_replayed=len(license_rows),scope='Frozen-outcome replay; model refits and execution-dependent timings are not rerun.')


def verify_privacy(output: Path) -> dict:
    errors=check_inventory(output,'manifest.json',{'outcomes.jsonl','budget_frontier.csv','summary.json','provenance.json'})
    if errors:return dict(valid=False,errors=errors)
    cases={c.case_id:c for c in make_valuation_contribution_cases()}
    provenance=json.loads((output/'provenance.json').read_text());protocol=provenance['protocol']
    methods=[*protocol['primary_methods'],*protocol['nonprivate_companions'],'bounded_owner_laplace','shapley_exact']
    private={*protocol['primary_methods'],'bounded_owner_laplace'}
    expected={(c,e,m,s) for c in cases for e in protocol['epsilons'] for m in methods
              for s in (provenance['seeds'] if m in private else provenance['seeds'][:1])}
    rows=list(map(json.loads,(output/'outcomes.jsonl').open()));keys=[(r['case_id'],r['epsilon'],r['method_id'],r['seed']) for r in rows]
    if len(keys)!=len(expected) or set(keys)!=expected:errors.append('case_epsilon_method_seed_inventory')
    for r in rows:
        values=evaluate_valuation_metrics(cases[r['case_id']],parse_outcome('valuation',r['score_release']))
        for key in ('utility_recovery','topk_test_utility'):
            value=values[key].value if values[key].applicable else None
            if r[key]!=value:errors.append(('metric',r['case_id'],r['method_id'],key))
    for row in csv.DictReader((output/'budget_frontier.csv').open()):
        selected=[r for r in rows if r['epsilon']==float(row['epsilon']) and r['method_id']==row['method_id']]
        grouped=defaultdict(list)
        for r in selected:grouped[r['case_id']].append(r)
        correlations=[fmean(r['utility_recovery'] for r in rs if r['utility_recovery'] is not None)
                      for rs in grouped.values() if any(r['utility_recovery'] is not None for r in rs)]
        checks=dict(dataset_count=len(grouped),correlation_datasets=len(correlations),
            mean_rank_recovery=fmean(correlations) if correlations else None,
            mean_test_utility=fmean(fmean(r['topk_test_utility'] for r in rs) for rs in grouped.values()),
            mean_cached_seconds=fmean(r['cached_runtime_seconds'] for r in selected),
            mean_utility_calls=fmean(r['utility_calls'] for r in selected if r['utility_calls'] is not None))
        for key,value in checks.items():
            if not (row[key]=='' if value is None else math.isclose(float(row[key]),value,abs_tol=1e-12)):
                errors.append(('frontier_summary',row['epsilon'],row['method_id'],key))
    return dict(valid=not errors,errors=errors,outcome_count=len(rows),outcome_metrics_replayed=2*len(rows),
                scope='Recompute public-data evaluation from saved score vectors; no privacy attack or deployed-release certification.')
