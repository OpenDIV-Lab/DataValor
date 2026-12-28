"""Dataset transfer and fixed query-budget diagnostics over frozen ML utilities."""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from dataclasses import replace
from pathlib import Path
from statistics import fmean

from .market_decisions import analyze_decisions,case_method_rows,make_cases
from .registry import MethodRegistry
from .runner import BenchmarkConfig,build_registry,run_benchmark


class UtilityBudgetExceeded(RuntimeError):
    pass


class BudgetedMethod:
    def __init__(self,method,limit: int):
        self.method=method;self.spec=method.spec;self.limit=limit

    def allocate(self,case,seed):
        calls=0
        def utility(owners):
            nonlocal calls
            calls+=1
            if calls>self.limit:
                raise UtilityBudgetExceeded(f'utility query cap {self.limit} exhausted')
            return case.utility(owners)
        return self.method.allocate(replace(case,utility=utility),seed)


def capped_registry(methods: list[str],limit: int) -> MethodRegistry:
    base=build_registry();registry=MethodRegistry()
    for spec in base.specs():
        if spec.method_id in methods:
            registry.register(spec,lambda params,m=spec.method_id: BudgetedMethod(base.create(m,params),limit))
        else:registry.register(spec,lambda params,m=spec.method_id:base.create(m,params))
    return registry


def write_csv(path: Path,rows: list[dict]):
    with path.open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]) if rows else []);w.writeheader();w.writerows(rows)


def extend_analysis(output: Path,games: dict,records: list,profiles: dict,protocol: dict) -> dict:
    raw=list(csv.DictReader((output/'case_method_summary.csv').open()))
    indexed={r['game_id']:r for r in records}
    rows=[]
    for r in raw:
        row=dict(r)
        for field in ['qualified','complete','payment_complete','budget_feasible','seller_ir']:
            row[field]=row[field]=='True'
        for field in ['mean_oracle_ratio','validation_utility','test_utility']:
            row[field]=float(row[field]) if row[field] else None
        # Replicate/model/partition IDs stay nested within one dataset family.
        row['platform']=indexed[r['dataset_id']]['dataset_family'];rows.append(row)
    transfer=analyze_decisions(rows,tolerance=protocol['practical_tie_tolerance'])
    transfer['unit_kind']='dataset_family'
    transfer['interpretation']='Overlapping leave-one-dataset-family-out folds; seeds, models and partitions are nested, not independent markets.'
    (output/'dataset_transfer.json').write_text(json.dumps(transfer,indent=2,sort_keys=True)+'\n')

    # A smaller declared slice isolates query budget, without rerunning all price cells.
    one_profile={**profiles,'cohorts':profiles['cohorts'][:1]}
    slice_protocol={**protocol,'budget_ratios':[0.4],'cost_utility_alignments':['permuted']}
    cases=make_cases(games,one_profile,slice_protocol)
    cost_rows=[]
    for cap in protocol['query_caps']:
        config=BenchmarkConfig(protocol['study_id']+f'-cap{cap}',str(output),tuple(protocol['seeds']),
            {'procurement':{m:{} for m in [*protocol['methods'],protocol['oracle']]}},
            {'procurement':tuple(c.case_id for c in cases)},strategic_audit=False)
        results=run_benchmark(config,registry=capped_registry(protocol['methods'],cap),cases={'procurement':cases})
        from .report import write_jsonl
        write_jsonl(results,output/f'query_cap_{cap}_raw.jsonl')
        summary=case_method_rows(results,cases,games,protocol)
        for method in protocol['methods']:
            observed=[r for r in summary if r['method_id']==method]
            valid=[r for r in observed if r['qualified'] and r['mean_oracle_ratio'] is not None]
            cost_rows.append(dict(method_id=method,query_cap=cap,case_count=len(observed),
                completed_cases=sum(r['complete'] for r in observed),qualified_cases=len(valid),
                mean_qualified_ratio=fmean(r['mean_oracle_ratio'] for r in valid) if valid else None,
                mean_test_utility=fmean(r['test_utility'] for r in valid) if valid else None,
                max_native_calls=max((r.outcome['diagnostics']['resource_usage']['utility_oracle_calls']
                                     for r in results if r.method_id==method and r.status=='completed'),default=None)))
    write_csv(output/'quality_cost.csv',cost_rows)
    return {'dataset_family_count':len({r['dataset_family'] for r in records}),
            'task_count':len({r['task'] for r in records}),'model_count':len({r['model'] for r in records}),
            'partition_count':len({r['partition'] for r in records}),'owner_game_count':len(records),
            'cost_rows':len(cost_rows),'cold_model_fits':sum(r['model_fits'] for r in records),
            'cold_build_seconds':sum(r['cold_build_seconds'] for r in records)}
