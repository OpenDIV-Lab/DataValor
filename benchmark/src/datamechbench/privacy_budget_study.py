"""Matched epsilon sweeps with explicit primary, comparator and companion roles."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import time
from collections import defaultdict
from pathlib import Path
from statistics import fmean

import numpy as np

from .metrics import evaluate_valuation_metrics
from .models import ValuationOutput
from .outcomes import serialize_outcome
from .registry import validate_output
from .runner import build_registry
from .settings.valuation import make_valuation_contribution_cases


def bounded_owner_release(scores: dict[str,float],epsilon: float,seed: int) -> ValuationOutput:
    """Standard Laplace release of a clipped, fixed-dimension owner vector.

    Each coordinate is clipped to [-1,1]; the conservative global L1 bound
    is 2*d for d public owner coordinates. This is a benchmark-native control,
    not an implementation attributed to a new valuation paper. Only the noisy
    score vector belongs to the privacy release; evaluator metrics do not.
    """
    if not math.isfinite(epsilon) or epsilon<=0 or not scores:raise ValueError('positive finite epsilon and nonempty scores required')
    if not all(math.isfinite(v) for v in scores.values()):raise ValueError('finite scores required')
    owners=sorted(scores);bound=2*len(owners)
    rng=np.random.default_rng(seed)
    values=np.clip([scores[o] for o in owners],-1.,1.)+rng.laplace(0,bound/epsilon,len(owners))
    return ValuationOutput(dict(zip(owners,map(float,values),strict=True)),
        diagnostics={'privacy_epsilon':epsilon,'privacy_delta':0.,'global_l1_bound':bound,
                     'accountant':'bounded-vector Laplace','role':'benchmark_native_comparator'},
        utility_calls=2**len(owners))


def run_privacy_budget_study(protocol: dict,output: Path) -> dict:
    output.mkdir(parents=True,exist_ok=True);registry=build_registry();rows=[]
    cases=make_valuation_contribution_cases()
    build_seconds=0.
    for case in cases:
        started=time.perf_counter()
        exact=registry.create('shapley_exact').evaluate(case,seed=protocol['seeds'][0])
        # Warm the fixed utility evaluator before timing any competing algorithm.
        evaluate_valuation_metrics(case,exact)
        build_seconds+=time.perf_counter()-started
        for epsilon in protocol['privacy']['epsilons']:
            for method in [*protocol['privacy']['primary_methods'],*protocol['privacy']['nonprivate_companions'],
                           'bounded_owner_laplace','shapley_exact']:
                private=method in {*protocol['privacy']['primary_methods'],'bounded_owner_laplace'}
                seeds=protocol['seeds'] if private else protocol['seeds'][:1]
                params={'epsilon':epsilon,'delta':protocol['privacy']['delta'],'q':1.,'q_test':1.,'k':5,'tau':-.4}
                for seed in seeds:
                    started=time.perf_counter()
                    if method=='bounded_owner_laplace':
                        # Charge the native control for constructing the score vector,
                        # using the same warmed evaluator as the exact companion.
                        native=registry.create('shapley_exact').evaluate(case,seed=seed)
                        out=bounded_owner_release(dict(native.scores),epsilon,seed)
                    else:
                        implementation=registry.create(method,params if method.startswith('dp_') else {})
                        out=implementation.evaluate(case,seed=seed)
                        validate_output(implementation.spec,case,out)
                    elapsed=time.perf_counter()-started
                    metrics=evaluate_valuation_metrics(case,out)
                    row=dict(case_id=case.case_id,epsilon=epsilon,delta=0. if method=='bounded_owner_laplace' else protocol['privacy']['delta'] if private else None,
                        method_id=method,seed=seed,role='primary' if method in protocol['privacy']['primary_methods'] else 'comparator' if private else 'nonprivate_companion',
                        score_release=serialize_outcome('valuation',out),cached_runtime_seconds=elapsed,
                        utility_recovery=metrics['utility_recovery'].value if metrics['utility_recovery'].applicable else None,
                        topk_test_utility=metrics['topk_test_utility'].value if metrics['topk_test_utility'].applicable else None,
                        utility_calls=out.utility_calls)
                    rows.append(row)
    with (output/'outcomes.jsonl').open('w') as f:
        for r in rows:f.write(json.dumps(r,sort_keys=True)+'\n')
    grouped=defaultdict(list)
    for r in rows:grouped[(r['epsilon'],r['method_id'])].append(r)
    summary=[]
    for (epsilon,method),rs in sorted(grouped.items()):
        # Seed-average inside dataset before macro-averaging the three datasets.
        datasets=defaultdict(list)
        for r in rs:datasets[r['case_id']].append(r)
        correlations=[fmean(r['utility_recovery'] for r in ds if r['utility_recovery'] is not None)
                      for ds in datasets.values() if any(r['utility_recovery'] is not None for r in ds)]
        summary.append(dict(epsilon=epsilon,method_id=method,role=rs[0]['role'],dataset_count=len(datasets),
            correlation_datasets=len(correlations),mean_rank_recovery=fmean(correlations) if correlations else None,
            mean_test_utility=fmean(fmean(r['topk_test_utility'] for r in ds) for ds in datasets.values()),
            mean_cached_seconds=fmean(r['cached_runtime_seconds'] for r in rs),
            mean_utility_calls=fmean(r['utility_calls'] for r in rs if r['utility_calls'] is not None)))
    with (output/'budget_frontier.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(summary[0]));w.writeheader();w.writerows(summary)
    result=dict(outcome_count=len(rows),epsilon_count=len(protocol['privacy']['epsilons']),dataset_count=len(cases),
                primary_method_count=len(protocol['privacy']['primary_methods']),additional_comparator_count=1,
                cold_evaluator_warmup_seconds=build_seconds,
                claim_scope='Three fixed public classification datasets. Two paper-specialized primary methods and a conservatively calibrated native comparator; no new primary privacy-procurement method or deployment guarantee.')
    (output/'summary.json').write_text(json.dumps(result,sort_keys=True,indent=2)+'\n')
    provenance={'source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                'protocol':protocol['privacy'],'seeds':protocol['seeds'],
                'release_scope':'Only noisy owner scores under fixed public owner IDs. Benchmark seeds and evaluation metrics are for public-data reproducibility, not a deployed private release.'}
    (output/'provenance.json').write_text(json.dumps(provenance,sort_keys=True,indent=2)+'\n')
    manifest={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(output.iterdir()) if p.is_file() and p.name!='manifest.json'}
    (output/'manifest.json').write_text(json.dumps(manifest,sort_keys=True,indent=2)+'\n')
    return result
