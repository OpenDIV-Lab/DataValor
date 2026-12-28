from __future__ import annotations

import itertools
from pathlib import Path

from datamechbench.market_decisions import FrozenOwnerGame, analyze_decisions, make_cases, verify_study


def test_assignment_stress_preserves_observed_price_multiset_and_budget() -> None:
    owners = tuple(f'o{i}' for i in range(8))
    utility = {','.join(s): float(sum(int(o[1:])+1 for o in s))
               for n in range(9) for s in itertools.combinations(owners, n)}
    game = FrozenOwnerGame('toy', owners, utility, {})
    profiles = {'cohorts': [dict(cohort_id='market-mode', platform='Market', price_mode='one-off',
        source_row_count=100, reported_costs={o: str(i+1) for i, o in enumerate(owners)})]}
    protocol = dict(budget_ratios=[0.4], cost_utility_alignments=['positive','negative','permuted'],
                    permutation_seed=7)
    cases = make_cases({'toy':game}, profiles, protocol)
    assert len(cases) == 3
    assert len({c.public.budget for c in cases}) == 1
    assert all(sorted(c.public.reported_costs.values()) == list(range(1,9)) for c in cases)
    assert cases[0].public.reported_costs['o7'] == 8
    assert cases[1].public.reported_costs['o7'] == 1
    # No test-set utility is present: test data cannot enter case assignment.
    assert all(c.metadata['independent_block'] == 'Market' for c in cases)


def _row(case: str, platform: str, method: str, value, qualified: bool) -> dict:
    return dict(case_id=case, platform=platform, method_id=method, mean_oracle_ratio=value,
                qualified=qualified, cohort_id=platform, dataset_id='data', budget_ratio=0.4,
                alignment='positive')


def test_missing_outputs_and_invalid_high_scores_do_not_win_qualified_selection() -> None:
    rows = [_row('one','A','invalid',1.2,False), _row('one','A','valid',0.8,True),
            _row('one','A','tie',0.8,True), _row('one','A','missing',None,False)]
    result = analyze_decisions(rows)
    [decision] = result['decisions']
    assert decision['raw_winners'] == ['invalid']
    assert decision['qualified_winners'] == ['valid','tie']
    assert decision['qualification_gap'] == 1.2-0.8
    assert decision['raw_winner_all_ineligible'] is True
    assert result['empty_qualified_cases'] == 0


def test_platform_transfer_does_not_select_using_target_performance() -> None:
    rows = [_row('a','A','m1',0.9,True),_row('a','A','m2',0.4,True),
            _row('b','B','m1',0.2,True),_row('b','B','m2',1.0,True)]
    result = analyze_decisions(rows)
    target = next(r for r in result['platform_transfers']
                  if r['platform']=='B' and r['policy']=='constraint_qualified')
    assert target['method_id'] == 'm1'
    assert target['mean_qualified_regret'] == 0.8


def test_verifier_rejects_an_empty_or_truncated_inventory(tmp_path: Path) -> None:
    (tmp_path/'manifest.json').write_text('{}')
    assert verify_study(tmp_path)['valid'] is False
