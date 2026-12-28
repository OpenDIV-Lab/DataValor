"""Descriptive findings with dataset families, completion, and empty baselines explicit."""
from __future__ import annotations
import csv
import itertools
import json
from collections import defaultdict
from pathlib import Path
from statistics import fmean

from .extension_analysis import write_csv
from .market_decisions import FrozenOwnerGame, make_cases
from .report import load_jsonl_results


def audit_game_structure(g: FrozenOwnerGame) -> dict:
    monotone=0;edges=0;submodular=0;squares=0
    for n in range(len(g.owner_ids)+1):
        for subset in itertools.combinations(g.owner_ids,n):
            remaining=sorted(set(g.owner_ids)-set(subset));value=g.utility_for_owners(subset)
            for owner in remaining:
                edges+=1
                monotone+=g.utility_for_owners((*subset,owner))<value-1e-12
            for a,b in itertools.combinations(remaining,2):
                squares+=1
                submodular+=(g.utility_for_owners((*subset,a))+g.utility_for_owners((*subset,b))
                             < value+g.utility_for_owners((*subset,a,b))-1e-12)
    return dict(monotonicity_violations=monotone,monotonicity_checks=edges,
                submodularity_violations=submodular,submodularity_checks=squares)


def derive_findings(output: Path, destination: Path) -> dict:
    protocol=json.loads((output/'protocol.json').read_text())
    profiles=json.loads((output/'price_profiles.json').read_text())
    games={k:FrozenOwnerGame(v['dataset_id'],tuple(v['owner_ids']),v['utility_table'],v['test_table'])
           for k,v in json.loads((output/'games.json').read_text()).items()}
    records={r['game_id']:r for r in json.loads((output/'task_inventory.json').read_text())}
    structure=[]
    for key,g in games.items():
        record=records[key]
        structure.append(dict(game_id=key,dataset_family=record['dataset_family'],task=record['task'],
            model=record['model'],partition=record['partition'],split_seed=record['split_seed'],
            **audit_game_structure(g),
            empty_utility=g.utility_for_owners(()),full_utility=g.utility_for_owners(g.owner_ids)))
    results=load_jsonl_results(output/'raw_results.jsonl')
    summary=list(csv.DictReader((output/'case_method_summary.csv').open()))
    eligible={(r['case_id'],r['method_id']) for r in summary if r['qualified']=='True'}
    native_cases={c.case_id:c for c in make_cases(games,profiles,protocol)}
    grouped=defaultdict(list)
    for row in results:
        if (row.case_id,row.method_id) in eligible:grouped[(row.case_id,row.method_id)].append(row)
    family_rows=defaultdict(list)
    for (case,method),rs in grouped.items():
        meta=records[native_cases[case].metadata['dataset_id']]
        pair={}
        for name in ('oracle_ratio','normalized_oracle_gain_ratio'):
            values=[float(r.metrics[name].value) for r in rs if r.metrics[name].applicable]
            pair[name]=fmean(values) if values else None
        family_rows[(meta['dataset_family'],method)].append(pair)
    normalized=[]
    for (family,method),rs in sorted(family_rows.items()):
        gain=[r['normalized_oracle_gain_ratio'] for r in rs if r['normalized_oracle_gain_ratio'] is not None]
        normalized.append(dict(dataset_family=family,method_id=method,qualified_case_count=len(rs),
            nonzero_gain_cases=len(gain),mean_total_utility_ratio=fmean(r['oracle_ratio'] for r in rs),
            mean_gain_ratio=fmean(gain) if gain else None))
    rank_changes=0;comparable=0
    for family in protocol['dataset_families']:
        rs=[r for r in normalized if r['dataset_family']==family and r['mean_gain_ratio'] is not None]
        if not rs:continue
        comparable+=1
        total=max(r['mean_total_utility_ratio'] for r in rs);gain=max(r['mean_gain_ratio'] for r in rs)
        total_winners={r['method_id'] for r in rs if abs(r['mean_total_utility_ratio']-total)<1e-12}
        gain_winners={r['method_id'] for r in rs if abs(r['mean_gain_ratio']-gain)<1e-12}
        rank_changes+=total_winners!=gain_winners
    result=dict(game_count=len(structure),dataset_family_count=len(protocol['dataset_families']),
        games_violating_monotonicity=sum(r['monotonicity_violations']>0 for r in structure),
        games_violating_submodularity=sum(r['submodularity_violations']>0 for r in structure),
        normalization_comparable_families=comparable,normalization_winner_set_changes=rank_changes,
        evidence_class='exploratory_controlled_extension',
        unit='Dataset families; seeds/models/partitions/price cells remain nested. Conditional method means use their own qualified support, not a matched causal comparison.',
        interpretation='Measured ML utilities can violate procurement theorems assumptions. Violations mark applicability; they do not refute conditional theorems. Empty-baseline gain ratios expose the value added by acquired data.')
    destination.mkdir(parents=True,exist_ok=True)
    write_csv(destination/'task_structure.csv',structure)
    write_csv(destination/'normalization_by_family.csv',normalized)
    (destination/'findings.json').write_text(json.dumps(result,indent=2,sort_keys=True)+'\n')
    return result
