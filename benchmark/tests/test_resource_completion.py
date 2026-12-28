import itertools

import numpy as np
import pytest
from datamechbench.dam_bridge import PublicOffer, validate_purchase
from datamechbench.fresh_confirmation import confirm_differences, exact_sign_flip
from datamechbench.scale_frontier import CoverageGame, coverage_reference


def test_public_quote_and_budget_semantics():
    offer = PublicOffer("one", 100, 25.0)
    assert offer.quote(20) == 5.0
    assert validate_purchase({"one": offer}, {"one": 20}, 5.0)["budget_feasible"]
    assert not validate_purchase({"one": offer}, {"one": 21}, 5.0)["budget_feasible"]
    with pytest.raises(ValueError):
        offer.quote(101)
    with pytest.raises(ValueError):
        offer.quote(1.5)
    with pytest.raises(ValueError):
        offer.quote(True)
    with pytest.raises(ValueError):
        validate_purchase({"one": offer}, {}, 10.0)


def test_milp_reference_agrees_with_finite_enumeration_and_constrains_costs():
    matrix = np.array([[1, 1, 0, 0], [0, 1, 1, 0], [0, 0, 0, 1]], dtype=bool)
    costs = np.array([2.0, 2.0, 1.0])
    budget = 3.0
    result = coverage_reference(matrix, costs, budget)
    g = CoverageGame(("a", "b", "c"), matrix, matrix)
    best = max(
        g.utility([g.owner_ids[i] for i in s])
        for k in range(4)
        for s in itertools.combinations(range(3), k)
        if sum(costs[list(s)]) <= budget
    )
    assert result["certified_optimal"]
    assert result["lower_bound"] == best == 0.75
    assert result["upper_bound"] == pytest.approx(best)
    with pytest.raises(ValueError):
        coverage_reference(matrix, [2.0, float("nan"), 1.0], budget)


def test_coverage_is_diminishing_and_empty_set_is_zero():
    g = CoverageGame(
        ("a", "b"), np.array([[1, 1, 0], [0, 1, 1]], dtype=bool), np.zeros((2, 3), dtype=bool)
    )
    assert g.utility(()) == 0
    assert g.utility(("a", "b")) == 1
    assert g.utility(("a",)) + g.utility(("b",)) >= g.utility(("a", "b"))
    assert g.utility(("a", "b"), True) == 0


def test_exact_sign_flip_uses_family_units_and_retains_nulls():
    assert exact_sign_flip([1.0] * 8) == 2 / 256
    assert exact_sign_flip([0.0] * 8) == 1
    assert exact_sign_flip([1.0, -1.0]) == 1


def test_confirmation_requires_both_holm_and_practical_interval():
    families = {str(i): 0.005 for i in range(8)}
    differences = {"small": families, "null": {str(i): 0.0 for i in range(8)}}
    result = confirm_differences(
        differences, [dict(id=k, practical_margin=0.01) for k in differences]
    )
    assert result[0]["holm_adjusted_p"] == 0.015625
    assert result[0]["decision"] == "not_confirmed"
    differences["small"] = {str(i): 0.02 for i in range(8)}
    result = confirm_differences(
        differences, [dict(id=k, practical_margin=0.01) for k in differences]
    )
    assert result[0]["decision"] == "confirmed"
    assert result[1]["decision"] == "not_confirmed"


def test_missing_primary_family_is_not_silently_dropped_or_imputed():
    differences = {
        "first": {str(i): 0.1 for i in range(6)},
        "second": {str(i): 0.0 for i in range(8)},
    }
    result = confirm_differences(
        differences,
        [dict(id=k, practical_margin=0.01) for k in differences],
        {str(i) for i in range(8)},
    )
    assert result[0]["decision"] == "not_testable"
    assert result[0]["raw_p"] is None and result[0]["confidence_interval"] is None
    assert result[0]["missing_families"] == ["6", "7"]
    assert result[1]["decision"] == "not_confirmed"


def test_daved_wrapper_does_not_send_labels_to_author_code(monkeypatch):
    from datamechbench import acquisition_resources as a

    seen = []

    def evaluate(seller, y_s, buyer, y_b, indices, inverse_covariance=None):
        seen.append((y_s.copy(), y_b.copy()))
        return {"mse_error": 0.0}

    monkeypatch.setattr(a.author, "evaluate_indices", evaluate)
    rng = np.random.default_rng(11)
    seller = rng.normal(size=(16, 3))
    buyer = rng.normal(size=(7, 3))
    weights = a.author_weights(seller, buyer, np.ones(16), 3)
    assert len(seen) == 3 and all(np.all(x == 0) and np.all(y == 0) for x, y in seen)
    assert np.isfinite(weights).all()


def test_daved_native_core_retains_source_and_declares_refreshed_variant(tmp_path):
    from datamechbench.acquisition_resources import daved_native_weights, external_core_parity

    assert external_core_parity(tmp_path / "parity.json")["passed"]
    rng = np.random.default_rng(233)
    seller = rng.normal(size=(24, 4))
    buyer = rng.normal(size=(11, 4))
    costs = rng.uniform(0.2, 1.0, 24)
    source = daved_native_weights(seller, buyer, costs, 7)
    refreshed = daved_native_weights(seller, buyer, costs, 7, refresh_loss=True)
    assert np.max(np.abs(source - refreshed)) > 0.01
    assert source.sum() == pytest.approx(1.0) and refreshed.sum() == pytest.approx(1.0)


def test_personalized_count_release_matches_weighted_flip_definition():
    from datamechbench.private_count_completion import pe_count_probabilities

    probabilities = pe_count_probabilities([1, 0, 1], [0.2, 0.5, 0.7])
    weights = np.exp(np.array([-0.9, -0.2, 0.0, -0.5]) / 2)
    assert probabilities == pytest.approx(weights / weights.sum())
    assert pe_count_probabilities([], []).tolist() == [1.0]
    with pytest.raises(ValueError):
        pe_count_probabilities([0.5], [1.0])
    with pytest.raises(ValueError):
        pe_count_probabilities([1], [-1.0])


def test_smq_completes_private_query_and_separates_expected_from_hard_budget():
    from decimal import Decimal

    from datamechbench.models import ProcurementInput
    from datamechbench.private_count_completion import smq_count

    owners = ("a", "b", "c", "d")
    case = ProcurementInput(
        owners,
        {o: Decimal(".1") for o in owners},
        Decimal("1"),
        lambda s: len(s),
        metadata={
            "private_bits": dict(zip(owners, [1, 1, 0, 0], strict=True)),
            "privacy_requirements": {o: 1.0 for o in owners},
        },
    )
    result = smq_count(case, 19)
    assert result.selected_ids == owners
    assert result.diagnostics["expected_payment"] == pytest.approx(1.0)
    assert sum(p.amount for p in result.payments) > case.budget
    assert 0 <= result.diagnostics["private_query_estimate"] <= 4
    assert result.diagnostics["native_budget_contract"] == "expected_payment"


def test_private_release_view_never_serializes_evaluator_truth_or_seed():
    from datamechbench.models import MarketOutcome
    from datamechbench.private_count_completion import public_count_release

    outcome = MarketOutcome(
        diagnostics={
            "private_query_estimate": 3.0,
            "privacy_epsilon": 1.0,
            "private_query_truth": 4.0,
            "private_bits": [1, 1, 1, 1],
            "seed": 22,
            "query_pmf": [0.1, 0.9],
        }
    )
    release = public_count_release(outcome)
    assert release["estimate"] == 3.0
    assert not {"private_query_truth", "private_bits", "seed", "query_pmf"} & set(release)


def test_controlled_offers_do_not_inherit_observed_listing_provenance():
    from datamechbench.market_decisions import FrozenOwnerGame, make_cases

    game = FrozenOwnerGame(
        "toy",
        ("o0", "o1"),
        {"": 0.0, "o0": 0.3, "o1": 0.4, "o0,o1": 0.8},
        {"": 0.0, "o0": 0.3, "o1": 0.4, "o0,o1": 0.8},
    )
    profiles = {
        "cohorts": [
            dict(
                cohort_id="specified",
                platform="controlled",
                price_mode="one-off",
                source_row_count=2,
                reported_costs={"o0": ".2", "o1": ".3"},
            )
        ]
    }
    protocol = dict(budget_ratios=[0.5], cost_utility_alignments=["permuted"], permutation_seed=9)
    observed = make_cases({"toy": game}, profiles, protocol)[0]
    controlled = make_cases(
        {"toy": game}, profiles, {**protocol, "price_evidence_semantics": "specified_offers"}
    )[0]
    assert "observed_listing_price_shape" in observed.metadata["assumptions"]
    assert "observed_listing_price_shape" not in controlled.metadata["assumptions"]
    assert controlled.metadata["source_listing_count"] == 0
    assert controlled.public.metadata["source_market"] == "specified_offers"
    assert controlled.public.reported_costs == observed.public.reported_costs
    assert controlled.public.budget == observed.public.budget


def test_random_priority_preserves_sbba_distribution_without_seed_witness():
    import itertools
    from decimal import Decimal

    from datamechbench.finite_incentives import _trading_utility
    from datamechbench.models import TradeInput
    from datamechbench.random_coupling import expected_utility, priority_outcome

    base = TradeInput(
        "unit",
        ("b0", "b1"),
        ("s0", "s1"),
        {"b0": Decimal(3), "b1": Decimal(4)},
        {"s0": Decimal(1), "s1": Decimal(2)},
    )
    deviation = TradeInput(
        "unit", base.buyer_ids, base.seller_ids, base.bids, {"s0": Decimal(3), "s1": Decimal(2)}
    )
    assert (
        expected_utility(base, "s0", Decimal(1))
        == expected_utility(deviation, "s0", Decimal(1))
        == Decimal(1)
    )
    for priority in itertools.permutations(base.seller_ids):
        assert _trading_utility(
            priority_outcome(base, priority), "s0", Decimal(1), buyer=False
        ) == _trading_utility(priority_outcome(deviation, priority), "s0", Decimal(1), buyer=False)


def test_safe_historical_snapshot_preserves_utility_and_rejects_tampering(tmp_path):
    import numpy as np
    from datamechbench.data import OwnerDataset
    from datamechbench.historical_replay import load_cases, save_cases
    from datamechbench.models import ValuationCase

    d = OwnerDataset(
        "toy",
        (2, 1),
        np.array([0, 1]),
        np.array([2]),
        np.array([3]),
        np.array([[0.0], [1.0]]),
        np.array([0, 1]),
        np.array([[0.4]]),
        np.array([0]),
        np.array([[0.6]]),
        np.array([1]),
        {"o0": (0,), "o1": (1,)},
        {},
    )
    d._validation_cache[(0,)] = 0.75
    d._test_cache[(0,)] = 0.5
    case = ValuationCase(
        "v", d.owner_ids, d.utility_for_owners, "controlled", metadata={"owner_dataset": d}
    )
    save_cases({"valuation": (case,)}, tmp_path)
    restored = load_cases(tmp_path)["valuation"][0]
    assert restored.utility(("o0",)) == 0.75
    assert restored.metadata["owner_dataset"].utility_for_owners(("o0",), use_test=True) == 0.5
    (tmp_path / "cases.json").write_text("{}")
    with pytest.raises(ValueError, match="snapshot hash"):
        load_cases(tmp_path)
