"""Controlled multi-buyer licenses with reusable data and explicit access terms.

Policies are experimental inputs, not inferred legal terms or observed private
costs. The objective is incremental predictive utility, with payments in their
own units. All four methods are labeled diagnostic baselines or an oracle.
"""
from __future__ import annotations

import itertools
import json
import math
from collections import Counter
from dataclasses import asdict,dataclass
from pathlib import Path
from statistics import fmean
from typing import Mapping


@dataclass(frozen=True)
class LicenseCase:
    case_id: str
    owners: tuple[str,...]
    utility: tuple[Mapping[str,float],Mapping[str,float]]
    prices: Mapping[str,float]
    budgets: tuple[float,float]
    exclusive: bool
    allowed_purposes: Mapping[str,tuple[str,...]]
    valid_until: Mapping[str,int]
    buyer_purposes: tuple[str,str]=('training','analytics')
    requested_until: int=1

    def __post_init__(self):
        if not self.owners or len(set(self.owners))!=len(self.owners):
            raise ValueError('owner IDs must be nonempty and unique')
        for field in (self.prices,self.allowed_purposes,self.valid_until):
            if set(field)!=set(self.owners):raise ValueError('license fields must match owners')
        if any(not math.isfinite(p) or p<=0 for p in self.prices.values()):
            raise ValueError('prices must be positive and finite')
        if len(self.budgets)!=2 or any(not math.isfinite(b) or b<0 for b in self.budgets):
            raise ValueError('two finite nonnegative buyer budgets required')
        keys={','.join(s) for s in _subsets(self.owners)}
        if len(self.utility)!=2 or any(set(t)!=keys or any(not math.isfinite(v) for v in t.values()) for t in self.utility):
            raise ValueError('complete finite utility tables required')


def utility(case: LicenseCase,buyer: int,selected) -> float:
    table=case.utility[buyer]
    return float(table[','.join(sorted(selected))])-float(table[''])


def allowed(case: LicenseCase,buyer: int,owner: str) -> bool:
    return (case.buyer_purposes[buyer] in case.allowed_purposes[owner]
            and case.requested_until<=case.valid_until[owner])


def audit_allocation(case: LicenseCase,allocation) -> dict:
    if len(allocation)!=2:raise ValueError('exactly two buyers are required')
    counts=Counter(o for selected in allocation for o in selected)
    unknown=sum(o not in case.owners for o in counts)
    duplicate=sum(len(selected)-len(set(selected)) for selected in allocation)
    terms=sum(not allowed(case,b,o) for b,selected in enumerate(allocation)
              for o in selected if o in case.owners)
    exclusivity=sum(n>1 for n in counts.values()) if case.exclusive else 0
    payments=[sum(case.prices[o] for o in selected if o in case.prices) for selected in allocation]
    budgets=sum(p>limit+1e-9 for p,limit in zip(payments,case.budgets,strict=True))
    valid=not (unknown or duplicate or terms or exclusivity or budgets)
    value=sum(utility(case,b,selected) for b,selected in enumerate(allocation)) if not unknown and not duplicate else None
    return dict(valid=valid,incremental_utility=value,terms_violations=terms,
                exclusivity_violations=exclusivity,budget_violations=budgets,
                duplicate_grants=duplicate,unknown_owners=unknown,payments=payments,
                grant_count=sum(map(len,allocation)),reused_owner_count=sum(n>1 for n in counts.values()))


def _subsets(owners):
    return [s for n in range(len(owners)+1) for s in itertools.combinations(owners,n)]


def solve(case: LicenseCase,method: str):
    masks=_subsets(case.owners)
    if method in {'joint_oracle','independent'}:
        options=[]
        for b in range(2):
            options.append([s for s in masks if sum(case.prices[o] for o in s)<=case.budgets[b]+1e-9
                            and (method=='independent' or all(allowed(case,b,o) for o in s))])
        if method=='independent':
            return tuple(max(options[b],key=lambda s:(utility(case,b,s),-len(s),s)) for b in range(2))
        candidates=[(a,b) for a in options[0] for b in options[1]
                    if not case.exclusive or not set(a).intersection(b)]
        return max(candidates,key=lambda pair:(sum(utility(case,b,s) for b,s in enumerate(pair)),
                                               -sum(map(len,pair)),pair))
    if method not in {'single_use','rights_aware_greedy'}:raise ValueError(method)
    allocation=[set(),set()];spent=[0.,0.]
    while True:
        options=[]
        for b in range(2):
            for owner in case.owners:
                if owner in allocation[b] or not allowed(case,b,owner):continue
                if (case.exclusive or method=='single_use') and owner in allocation[1-b]:continue
                if spent[b]+case.prices[owner]>case.budgets[b]+1e-9:continue
                gain=utility(case,b,allocation[b]|{owner})-utility(case,b,allocation[b])
                if gain>1e-12:options.append((gain/case.prices[owner],gain,-b,owner))
        if not options:break
        _,_,negative_b,owner=max(options);b=-negative_b
        allocation[b].add(owner);spent[b]+=case.prices[owner]
    return tuple(tuple(sorted(s)) for s in allocation)


def run_license_study(games: dict,records: list,profiles: dict,protocol: dict,output: Path) -> dict:
    by_context={}
    for row in records:
        key=(row['dataset_family'],row['partition'],row['split_seed'])
        by_context.setdefault(key,{})[row['model']]=games[row['game_id']]
    rows=[];cases=[]
    for context,models in sorted(by_context.items()):
        if set(models)!={'linear','forest'}:continue
        owners=tuple(models['linear'].owner_ids[:4])
        tables=tuple({','.join(s):g.utility_for_owners(s) for s in _subsets(owners)}
                     for g in [models['linear'],models['forest']])
        for cohort in profiles['cohorts']:
            values=list(map(float,cohort['reported_costs'].values()))
            prices=dict(zip(owners,values[:4],strict=True))
            for ratio in (0.5,0.9):
                for exclusive,purpose,horizon in itertools.product([False,True],['open','restricted'],['current','expired']):
                    identity=f'{context}-{cohort["cohort_id"]}-{ratio}-{exclusive}-{purpose}-{horizon}'
                    rights={o:('training','analytics') for o in owners}
                    if purpose=='restricted':rights[owners[0]]=('analytics',);rights[owners[1]]=('training',)
                    expiry={o:3 for o in owners}
                    if horizon=='expired':expiry[owners[0]]=0;expiry[owners[-1]]=0
                    budget=ratio*sum(prices.values())
                    case=LicenseCase(identity,owners,tables,prices,(budget,budget),exclusive,rights,expiry)
                    cases.append(asdict(case))
                    optimum=solve(case,'joint_oracle')
                    best=audit_allocation(case,optimum)['incremental_utility']
                    for method in protocol['licensing']['methods']:
                        allocation=solve(case,method);audit=audit_allocation(case,allocation)
                        rows.append(dict(case_id=identity,method_id=method,dataset_family=context[0],
                            exclusive=exclusive,purpose=purpose,horizon=horizon,budget_ratio=ratio,
                            allocation=allocation,oracle_utility=best,**audit,
                            utility_ratio=audit['incremental_utility']/best if best>1e-12 else None))
    output.mkdir(parents=True,exist_ok=True)
    for name,items in [('cases.jsonl',cases),('outcomes.jsonl',rows)]:
        with (output/name).open('w') as f:
            for row in items:f.write(json.dumps(row,sort_keys=True)+'\n')
    summary={'case_count':len(cases),'outcome_count':len(rows),'methods':{}}
    for method in protocol['licensing']['methods']:
        rs=[r for r in rows if r['method_id']==method]
        valid=[r for r in rs if r['valid'] and r['utility_ratio'] is not None]
        nonexclusive=[r for r in valid if not r['exclusive']]
        summary['methods'][method]=dict(case_count=len(rs),invalid_count=sum(not r['valid'] for r in rs),
            terms_violation_cases=sum(r['terms_violations']>0 for r in rs),
            exclusivity_violation_cases=sum(r['exclusivity_violations']>0 for r in rs),
            valid_ratio_cases=len(valid),mean_valid_ratio=fmean(r['utility_ratio'] for r in valid) if valid else None,
            nonexclusive_mean_ratio=fmean(r['utility_ratio'] for r in nonexclusive) if nonexclusive else None,
            reused_owner_cases=sum(r['reused_owner_count']>0 for r in rs))
    summary['claim_scope']='Measured task utility; synthetic license policies, prices/cost proxies and two model-based buyers. Not observed transactions or legal interpretation.'
    (output/'summary.json').write_text(json.dumps(summary,sort_keys=True,indent=2)+'\n')
    return summary


def replay_license_study(output: Path) -> dict:
    cases={}
    for line in (output/'cases.jsonl').open():
        raw=json.loads(line);raw['owners']=tuple(raw['owners']);raw['utility']=tuple(raw['utility'])
        cases[raw['case_id']]=LicenseCase(**raw)
    errors=[];count=0;seen=set()
    expected={(case,method) for case in cases for method in ('independent','single_use','rights_aware_greedy','joint_oracle')}
    optima={key:sum(utility(case,b,s) for b,s in enumerate(solve(case,'joint_oracle'))) for key,case in cases.items()}
    for line in (output/'outcomes.jsonl').open():
        row=json.loads(line);case=cases[row['case_id']];audit=audit_allocation(case,row['allocation']);count+=1
        key=(row['case_id'],row['method_id'])
        if key in seen:errors.append((key,'duplicate_outcome'))
        seen.add(key)
        for key,value in audit.items():
            if row[key]!=value:errors.append((row['case_id'],row['method_id'],key))
        if abs(row['oracle_utility']-optima[row['case_id']])>1e-10:
            errors.append((key,'wrong_denominator'))
        if row['method_id']=='joint_oracle' and (not audit['valid'] or abs(audit['incremental_utility']-optima[row['case_id']])>1e-10):
            errors.append((row['case_id'],'oracle_mismatch'))
    if seen!=expected:errors.append(('incomplete_or_extra_case_method_inventory',))
    return dict(valid=not errors,outcome_count=count,errors=errors)
