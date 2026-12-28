"""Matched procurement decisions using listed-price shapes and fixed ML games.

The original six-method direct-market study is immutable. This extension uses
the common runner, includes the extended procurement suite, and makes the
unobserved price-to-utility assignment an explicit experimental factor.
"""

from __future__ import annotations

import csv
import hashlib
import itertools
import json
import random
from collections import defaultdict
from dataclasses import dataclass, replace
from pathlib import Path
from statistics import fmean
from typing import Any, Iterable, Mapping

from .direct_market_transfer import make_direct_market_procurement_cases, _outcome_guardrails
from .models import BenchmarkResult
from .outcomes import parse_outcome
from .reference_evaluation import audit_reference_results
from .report import load_jsonl_results, write_jsonl
from .runner import BenchmarkConfig, build_registry, run_benchmark

ARTIFACTS = ('protocol.json', 'price_profiles.json', 'games.json', 'raw_results.jsonl',
             'case_method_summary.csv', 'decision_impact.csv', 'platform_transfer.csv',
             'assignment_transfer.csv', 'summary.json')


@dataclass(frozen=True)
class FrozenOwnerGame:
    dataset_id: str
    owner_ids: tuple[str, ...]
    utility_table: Mapping[str, float]
    test_table: Mapping[str, float]

    def utility_for_owners(self, owners: Iterable[str], *, use_test: bool = False) -> float:
        key = ','.join(sorted(set(owners)))
        return float((self.test_table if use_test else self.utility_table)[key])

    def to_dict(self) -> dict[str, Any]:
        return dict(dataset_id=self.dataset_id, owner_ids=self.owner_ids,
                    utility_table=dict(self.utility_table), test_table=dict(self.test_table))


def freeze_games(games: Mapping[str, Any]) -> dict[str, FrozenOwnerGame]:
    """Persist train/validation/test utility without using test values to choose."""
    frozen = {}
    for dataset, game in sorted(games.items()):
        owners = tuple(game.owner_ids)
        subsets = [subset for n in range(len(owners) + 1)
                   for subset in itertools.combinations(owners, n)]
        validation = {','.join(sorted(s)): float(game.utility_for_owners(s)) for s in subsets}
        test = {','.join(sorted(s)): float(game.utility_for_owners(s, use_test=True)) for s in subsets}
        frozen[dataset] = FrozenOwnerGame(dataset, owners, validation, test)
    return frozen


def make_cases(games: Mapping[str, FrozenOwnerGame], profiles: Mapping[str, Any],
               protocol: Mapping[str, Any]) -> tuple[Any, ...]:
    base = make_direct_market_procurement_cases(
        games, profiles, budget_ratios=protocol['budget_ratios'])
    cases = []
    for case in base:
        owners = tuple(case.public.seller_ids)
        # Only validation-set singleton utility enters this assignment rule.
        by_utility = sorted(owners, key=lambda o: (case.public.seller_values[o], o))
        cost_multiset = sorted(case.public.reported_costs.values())
        for alignment in protocol['cost_utility_alignments']:
            ordered = list(cost_multiset)
            if alignment == 'negative':
                ordered.reverse()
            elif alignment == 'permuted':
                random.Random(int(protocol['permutation_seed'])).shuffle(ordered)
            elif alignment != 'positive':
                raise ValueError(f'unknown alignment:{alignment}')
            costs = dict(zip(by_utility, ordered, strict=True))
            public = replace(case.public, reported_costs=costs)
            metadata = dict(case.metadata)
            metadata.update(alignment=alignment, benchmark_setting='P-DIRECT-MARKET-DECISIONS',
                            evidence_scope='exploratory_listing_shape_and_measured_utility',
                            independent_block=metadata['platform'])
            semantics = protocol.get('price_evidence_semantics', 'observed_listing_shape')
            if semantics == 'specified_offers':
                public = replace(public, metadata={**public.metadata,
                    'source_market': 'specified_offers',
                    'benchmark_setting': 'P-CONTROLLED-OFFERS'})
                metadata.update(benchmark_setting='P-CONTROLLED-OFFERS',
                    evidence_scope='specified_offers_and_measured_utility',
                    source_listing_count=0, source_offer_count=len(owners),
                    assumptions=('controlled_posted_offers', 'specified_evaluator_costs',
                        'offers_are_not_observed_reservations', 'single_parameter_sellers'))
            elif semantics != 'observed_listing_shape':
                raise ValueError('unknown price evidence semantics: '+str(semantics))
            cases.append(replace(case, case_id=case.case_id+'-'+alignment,
                                 public=public, true_costs=dict(costs), metadata=metadata))
    return tuple(cases)


def _metric(row: BenchmarkResult, name: str) -> float | None:
    raw = row.metrics.get(name)
    if getattr(raw, 'applicable', True) is False:
        return None
    value = getattr(raw, 'value', raw)
    return None if value is None else float(value)


def case_method_rows(results: Iterable[BenchmarkResult], cases: Iterable[Any],
                     games: Mapping[str, FrozenOwnerGame], protocol: Mapping[str, Any]) -> list[dict]:
    """Aggregate seeds within each case; a failed/missing seed cannot qualify."""
    grouped = defaultdict(list)
    for row in results:
        grouped[(row.case_id, row.method_id)].append(row)
    registry = build_registry()
    out = []
    for case in cases:
        game = games[case.metadata['dataset_id']]
        for method in protocol['methods']:
            rows = grouped.get((case.case_id, method), [])
            spec = registry.create(method).spec
            expected_seeds = set(protocol['seeds'] if spec.stochastic else protocol['seeds'][:1])
            complete = {r.seed for r in rows if r.status == 'completed'} == expected_seeds
            quality = [_metric(r, 'oracle_ratio') for r in rows]
            utility = [_metric(r, 'realized_utility') for r in rows]
            payment_complete = complete and all(
                r.outcome is not None and _outcome_guardrails(
                    case, parse_outcome('procurement', r.outcome))[3]
                for r in rows)
            budget = complete and all(_metric(r, 'budget_violation') == 0 for r in rows)
            ir = complete and all(_metric(r, 'seller_ir_violation_count') == 0 for r in rows)
            test_values = [game.utility_for_owners(r.outcome['selected_ids'], use_test=True)
                           for r in rows if r.outcome is not None]
            out.append(dict(case_id=case.case_id, method_id=method,
                platform=case.metadata['platform'], cohort_id=case.metadata['cohort_id'],
                price_mode=case.metadata['price_mode'], dataset_id=game.dataset_id,
                alignment=case.metadata['alignment'], budget_ratio=case.metadata['budget_ratio'],
                complete=complete, payment_complete=payment_complete,
                budget_feasible=budget, seller_ir=ir,
                qualified=payment_complete and budget and ir,
                mean_oracle_ratio=fmean(quality) if complete and all(x is not None for x in quality) else None,
                validation_utility=fmean(utility) if complete and all(x is not None for x in utility) else None,
                test_utility=fmean(test_values) if complete and len(test_values) == len(rows) else None,
                role=spec.role, provenance_kind=spec.provenance_kind,
                seed_count=len(rows)))
    return out


def analyze_decisions(rows: list[dict], *, tolerance: float = 0.01) -> dict[str, Any]:
    """Keep ties, missingness, and platform units explicit in every decision."""
    by_case = defaultdict(list)
    for row in rows:
        by_case[row['case_id']].append(row)
    decisions = []
    for case, group in sorted(by_case.items()):
        raw = [r for r in group if r['mean_oracle_ratio'] is not None]
        qualified = [r for r in raw if r['qualified']]
        best = max((r['mean_oracle_ratio'] for r in raw), default=None)
        eligible_best = max((r['mean_oracle_ratio'] for r in qualified), default=None)
        winners = [r for r in raw if best is not None and abs(r['mean_oracle_ratio']-best) < 1e-12]
        valid_winners = [r for r in qualified if eligible_best is not None and
                         abs(r['mean_oracle_ratio']-eligible_best) < 1e-12]
        decisions.append(dict(case_id=case, platform=group[0]['platform'],
            raw_winners=[r['method_id'] for r in winners],
            qualified_winners=[r['method_id'] for r in valid_winners],
            raw_winner_any_ineligible=any(not r['qualified'] for r in winners),
            raw_winner_all_ineligible=bool(winners) and all(not r['qualified'] for r in winners),
            raw_practical_winners=[r['method_id'] for r in raw if best-r['mean_oracle_ratio'] <= tolerance],
            qualified_practical_winners=[r['method_id'] for r in qualified
                                         if eligible_best-r['mean_oracle_ratio'] <= tolerance],
            qualification_gap=None if best is None or eligible_best is None else best-eligible_best,
            empty_qualified=not qualified))

    # Transfer chooses on all OTHER platforms; every platform has equal weight.
    transfers = []
    platforms = sorted({r['platform'] for r in rows})
    methods = sorted({r['method_id'] for r in rows})
    for target in platforms:
        train = [r for r in rows if r['platform'] != target]
        test = [r for r in rows if r['platform'] == target]
        for policy in ('performance_only', 'constraint_qualified'):
            scores = {}
            for method in methods:
                selected = [r for r in train if r['method_id'] == method]
                if not selected or any(r['mean_oracle_ratio'] is None for r in selected):
                    continue
                if policy == 'constraint_qualified' and not all(r['qualified'] for r in selected):
                    continue
                values = defaultdict(list)
                for row in selected:
                    values[row['platform']].append(row['mean_oracle_ratio'])
                scores[method] = fmean(fmean(v) for v in values.values())
            best = max(scores.values(), default=None)
            tied = sorted(m for m, v in scores.items() if abs(v-best) < 1e-12) if scores else []
            for method in tied:
                selected = [r for r in test if r['method_id'] == method]
                shortfalls = []
                for row in selected:
                    peers = [r['mean_oracle_ratio'] for r in by_case[row['case_id']]
                             if r['qualified'] and r['mean_oracle_ratio'] is not None]
                    if row['mean_oracle_ratio'] is not None and peers and row['qualified']:
                        shortfalls.append(max(peers)-row['mean_oracle_ratio'])
                transfers.append(dict(platform=target, policy=policy, method_id=method,
                    tied_selection_count=len(tied), target_cases=len(selected),
                    ineligible_cases=sum(not r['qualified'] for r in selected),
                    comparable_regret_cases=len(shortfalls),
                    mean_qualified_regret=fmean(shortfalls) if shortfalls else None))
            if not tied:
                transfers.append(dict(platform=target, policy=policy, method_id=None,
                                      abstained=True, target_cases=len({r['case_id'] for r in test})))

    # Count assignment-induced changes within matched cohort/dataset/budget cells.
    matched = defaultdict(dict)
    matched_rows = defaultdict(dict)
    lookup = {r['case_id']: r for r in rows}
    for decision in decisions:
        row = lookup[decision['case_id']]
        key = (row['cohort_id'], row['dataset_id'], row['budget_ratio'])
        matched[key][row['alignment']] = tuple(decision['qualified_winners'])
    for row in rows:
        key = (row['cohort_id'], row['dataset_id'], row['budget_ratio'])
        matched_rows[key].setdefault(row['alignment'], {})[row['method_id']] = row
    paired_test_differences = []
    paired_ratio_differences = []
    for platform in platforms:
        selection = {policy:[r['method_id'] for r in transfers
                             if r['platform']==platform and r['policy']==policy
                             and r.get('method_id') is not None]
                     for policy in ('performance_only','constraint_qualified')}
        # Do not invent a tie break for this paired diagnostic.
        if any(len(selected) != 1 for selected in selection.values()):
            continue
        for group in by_case.values():
            if group[0]['platform'] != platform:
                continue
            index = {r['method_id']: r for r in group}
            raw = index[selection['performance_only'][0]]
            qualified = index[selection['constraint_qualified'][0]]
            if raw['qualified'] and qualified['qualified']:
                paired_ratio_differences.append(qualified['mean_oracle_ratio']-raw['mean_oracle_ratio'])
                if raw.get('test_utility') is not None and qualified.get('test_utility') is not None:
                    paired_test_differences.append(qualified['test_utility']-raw['test_utility'])
    assignment_transfer = []
    for key, alignments in sorted(matched_rows.items()):
        for source, target in itertools.permutations(sorted(alignments), 2):
            chosen = matched[key][source]
            target_rows = alignments[target]
            peers = [r['mean_oracle_ratio'] for r in target_rows.values()
                     if r['qualified'] and r['mean_oracle_ratio'] is not None]
            regret = [max(peers)-target_rows[m]['mean_oracle_ratio'] for m in chosen
                      if target_rows[m]['qualified'] and peers]
            assignment_transfer.append(dict(cohort_id=key[0], dataset_id=key[1],
                budget_ratio=key[2], source_alignment=source, target_alignment=target,
                source_winners=list(chosen), source_tie_count=len(chosen),
                ineligible_target_selections=sum(not target_rows[m]['qualified'] for m in chosen),
                optimistic_regret=min(regret) if regret else None,
                pessimistic_regret=max(regret) if regret else None))
    return dict(case_count=len(by_case), platform_count=len(platforms),
        case_method_count=len(rows), method_count=len(methods),
        constraint_changed_topset_cases=sum(set(d['raw_winners']) != set(d['qualified_winners']) for d in decisions),
        raw_winner_all_ineligible_cases=sum(d['raw_winner_all_ineligible'] for d in decisions),
        empty_qualified_cases=sum(d['empty_qualified'] for d in decisions),
        matched_assignment_cells=len(matched),
        assignment_changes_qualified_winners=sum(len(set(v.values())) > 1 for v in matched.values()),
        assignment_changes_practical_candidates=sum(
            len({tuple(d['qualified_practical_winners']) for d in decisions
                 if (lookup[d['case_id']]['cohort_id'], lookup[d['case_id']]['dataset_id'],
                     lookup[d['case_id']]['budget_ratio']) == key}) > 1 for key in matched),
        assignment_transfer_count=len(assignment_transfer),
        assignment_transfer_pessimistic_above_tolerance=sum(
            d['pessimistic_regret'] is not None and d['pessimistic_regret'] > tolerance
            for d in assignment_transfer),
        assignment_transfer_optimistic_above_tolerance=sum(
            d['optimistic_regret'] is not None and d['optimistic_regret'] > tolerance
            for d in assignment_transfer),
        maximum_assignment_regret=max((d['pessimistic_regret'] for d in assignment_transfer
                                       if d['pessimistic_regret'] is not None), default=None),
        assignment_transfers=assignment_transfer,
        common_qualified_target_cases=len(paired_ratio_differences),
        paired_mean_ratio_change=fmean(paired_ratio_differences) if paired_ratio_differences else None,
        paired_mean_test_utility_change=fmean(paired_test_differences) if paired_test_differences else None,
        platform_failures={policy:sum(r.get('ineligible_cases',0) for r in transfers
                                      if r['policy']==policy)
                           for policy in ('performance_only','constraint_qualified')},
        platform_target_cases={policy:sum(r['target_cases'] for r in transfers if r['policy']==policy)
                               for policy in ('performance_only','constraint_qualified')},
        decisions=decisions, platform_transfers=transfers,
        interpretation='Exploratory matched cells; platform folds are dependent and are not independent experiments.',
        practical_tie_tolerance=tolerance)


def _write_csv(path: Path, rows: list[dict]) -> None:
    with path.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]) if rows else [])
        writer.writeheader()
        writer.writerows(rows)


def execute_study(games: Mapping[str, FrozenOwnerGame], profiles: Mapping[str, Any],
                  protocol: Mapping[str, Any], output: Path) -> dict[str, Any]:
    output.mkdir(parents=True, exist_ok=True)
    cases = make_cases(games, profiles, protocol)
    methods = {m: {} for m in [*protocol['methods'], protocol['oracle']]}
    config = BenchmarkConfig(str(protocol['study_id']), str(output), tuple(protocol['seeds']),
        {'procurement': methods}, {'procurement': tuple(c.case_id for c in cases)}, strategic_audit=False)
    result = run_benchmark(config, cases={'procurement': cases})
    write_jsonl(result, output/'raw_results.jsonl')
    for filename, payload in [('protocol.json', protocol), ('price_profiles.json', profiles),
                              ('games.json', {k: v.to_dict() for k, v in games.items()})]:
        (output/filename).write_text(json.dumps(payload, sort_keys=True, indent=2)+'\n')
    return rebuild_analysis(output)


def rebuild_analysis(output: Path) -> dict[str, Any]:
    protocol = json.loads((output/'protocol.json').read_text())
    profiles = json.loads((output/'price_profiles.json').read_text())
    games = {k: FrozenOwnerGame(v['dataset_id'], tuple(v['owner_ids']), v['utility_table'], v['test_table'])
             for k, v in json.loads((output/'games.json').read_text()).items()}
    cases = make_cases(games, profiles, protocol)
    results = load_jsonl_results(output/'raw_results.jsonl')
    audit = audit_reference_results(results, cases={'procurement': cases})
    if not audit.passed:
        raise ValueError(f'outcome replay failed:{audit.errors}:{audit.metric_mismatches[:2]}')
    rows = case_method_rows(results, cases, games, protocol)
    summary = analyze_decisions(rows, tolerance=float(protocol['practical_tie_tolerance']))
    summary['outcome_replay'] = audit.to_dict()
    summary['run_count'] = len(results)
    summary['failed_runs'] = sum(r.status != 'completed' for r in results)
    _write_csv(output/'case_method_summary.csv', rows)
    _write_csv(output/'decision_impact.csv', summary['decisions'])
    _write_csv(output/'platform_transfer.csv', summary['platform_transfers'])
    _write_csv(output/'assignment_transfer.csv', summary['assignment_transfers'])
    (output/'summary.json').write_text(json.dumps(summary, sort_keys=True, indent=2)+'\n')
    manifest = {name: hashlib.sha256((output/name).read_bytes()).hexdigest() for name in ARTIFACTS}
    (output/'manifest.json').write_text(json.dumps(manifest, sort_keys=True, indent=2)+'\n')
    return {k: v for k, v in summary.items() if k not in {
        'decisions', 'platform_transfers', 'assignment_transfers', 'outcome_replay'}}


def verify_study(output: Path) -> dict[str, Any]:
    manifest = json.loads((output/'manifest.json').read_text())
    if set(manifest) != set(ARTIFACTS):
        return {'valid': False, 'errors': ['incomplete_or_extra_artifact_inventory']}
    errors = [name for name, digest in manifest.items()
              if Path(name).name != name or not (output/name).is_file()
              or hashlib.sha256((output/name).read_bytes()).hexdigest() != digest]
    if errors:
        return {'valid': False, 'errors': errors}
    # Rebuild to a temporary directory so verification never repairs its target.
    import shutil
    import tempfile
    with tempfile.TemporaryDirectory() as temporary:
        target = Path(temporary)
        for name in ('protocol.json', 'price_profiles.json', 'games.json', 'raw_results.jsonl'):
            shutil.copy2(output/name, target/name)
        rebuilt = rebuild_analysis(target)
        regenerated = json.loads((target/'manifest.json').read_text())
        errors.extend(name for name, digest in manifest.items() if regenerated.get(name) != digest)
    return {'valid': not errors, 'errors': errors, **rebuilt}
