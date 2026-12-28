from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from datamechbench.extension_analysis import BudgetedMethod, UtilityBudgetExceeded
from datamechbench.license_market import LicenseCase, audit_allocation, solve
from datamechbench.privacy_budget_study import bounded_owner_release
from datamechbench.task_games import load_task, owner_partition, train_game


def license_case(**changes):
    case = LicenseCase('one', ('o0',), ({'': 0., 'o0': 1.}, {'': 0., 'o0': 1.}),
                       {'o0': 1.}, (1., 1.), False,
                       {'o0': ('training', 'analytics')}, {'o0': 3})
    return replace(case, **changes)


def test_data_reuse_changes_optimum_and_single_use_control():
    case = license_case()
    assert audit_allocation(case, solve(case, 'joint_oracle'))['incremental_utility'] == 2
    assert audit_allocation(case, solve(case, 'rights_aware_greedy'))['reused_owner_count'] == 1
    assert audit_allocation(case, solve(case, 'single_use'))['incremental_utility'] == 1


def test_exclusivity_and_purpose_and_expiry_are_enforced():
    exclusive = license_case(exclusive=True)
    assert not audit_allocation(exclusive, solve(exclusive, 'independent'))['valid']
    assert audit_allocation(exclusive, solve(exclusive, 'joint_oracle'))['incremental_utility'] == 1
    purpose = license_case(allowed_purposes={'o0': ('training',)})
    assert audit_allocation(purpose, solve(purpose, 'joint_oracle'))['incremental_utility'] == 1
    expired = license_case(valid_until={'o0': 0})
    for method in ('single_use', 'rights_aware_greedy', 'joint_oracle'):
        assert audit_allocation(expired, solve(expired, method))['incremental_utility'] == 0
    assert not audit_allocation(expired, solve(expired, 'independent'))['valid']


def test_duplicate_grants_cannot_inflate_utility():
    audit = audit_allocation(license_case(), (('o0', 'o0'), ()))
    assert not audit['valid'] and audit['incremental_utility'] is None


@pytest.mark.parametrize('policy', ['iid', 'quantity_skew'])
def test_owner_partitions_are_complete_disjoint_and_deterministic(policy):
    rows = owner_partition(np.zeros(144), 6, policy, 67)
    flat = [i for group in rows.values() for i in group]
    assert sorted(flat) == list(range(144))
    assert rows == owner_partition(np.ones(144), 6, policy, 67)
    if policy == 'quantity_skew':
        assert len(rows['o5']) > len(rows['o0'])


def test_regression_training_never_depends_on_validation_or_test_targets(tmp_path):
    ds, task, _ = load_task('diabetes', 67, 120, tmp_path)
    game, meta = train_game(ds, task, 'linear', 'iid', 2, 2)
    # Alter only test labels: validation utility, fitted model, and normalization
    # must stay identical, while the independent test metric must change.
    changed = replace(ds, y_test=ds.y_test + 10000)
    other, _ = train_game(changed, task, 'linear', 'iid', 2, 2)
    assert game.utility_table == other.utility_table
    assert game.test_table != other.test_table
    splits = [set(meta[k]) for k in ('train_indices', 'validation_indices', 'test_indices')]
    assert not any(a & b for i, a in enumerate(splits) for b in splits[i+1:])


def test_query_cap_stops_method_before_excess_call():
    from dataclasses import dataclass
    @dataclass
    class Case:
        utility: object
    class Method:
        spec = SimpleNamespace(method_id='test')
        def allocate(self, case, seed):
            return [case.utility(()) for _ in range(3)]
    seen = []
    with pytest.raises(UtilityBudgetExceeded):
        BudgetedMethod(Method(), 2).allocate(Case(lambda s: seen.append(s)), 0)
    assert len(seen) == 2


def test_private_vector_has_explicit_conservative_bound_and_reproducible_seed():
    a = bounded_owner_release({'a': .2, 'b': -.2}, 1., 42)
    b = bounded_owner_release({'a': .2, 'b': -.2}, 1., 42)
    assert a.scores == b.scores
    assert a.diagnostics['global_l1_bound'] == 4
    assert a.diagnostics['privacy_delta'] == 0
    with pytest.raises(ValueError):
        bounded_owner_release({'a': 1.}, 0., 42)


def test_inventory_rejects_self_consistent_but_incomplete_packet(tmp_path):
    import hashlib, json
    from datamechbench.extension_verification import check_inventory
    (tmp_path/'only.json').write_text('{}')
    digest = hashlib.sha256((tmp_path/'only.json').read_bytes()).hexdigest()
    (tmp_path/'manifest.json').write_text(json.dumps({'only.json': digest}))
    assert 'incomplete_inventory' in check_inventory(tmp_path, 'manifest.json', {'required.json'})
    assert not check_inventory(tmp_path, 'manifest.json', {'only.json'})
    (tmp_path/'only.json').write_text('{"tamper": true}')
    assert check_inventory(tmp_path, 'manifest.json', {'only.json'})


def test_private_vector_rejects_nonfinite_scores():
    with pytest.raises(ValueError):
        bounded_owner_release({'a': float('nan')}, 1., 42)


@pytest.mark.parametrize('values,monotone,submodular', [
    ({'': 0., 'a': 1., 'b': 1., 'a,b': 2.}, 0, 0),
    ({'': 0., 'a': 1., 'b': 1., 'a,b': 3.}, 0, 1),
    ({'': 0., 'a': 1., 'b': 1., 'a,b': .5}, 2, 0),
])
def test_structural_audit_separates_additivity_complementarity_and_negative_marginals(values,monotone,submodular):
    from datamechbench.extension_findings import audit_game_structure
    from datamechbench.market_decisions import FrozenOwnerGame
    result = audit_game_structure(FrozenOwnerGame('test', ('a','b'), values, values))
    assert result['monotonicity_violations'] == monotone
    assert result['submodularity_violations'] == submodular
    assert result['monotonicity_checks'] == 4
    assert result['submodularity_checks'] == 1
