"""Economic counterexamples from independent review, not implementation mirrors."""

from dataclasses import replace
from decimal import Decimal as D

import pytest
from datamechbench.metrics import evaluate_procurement_metrics, evaluate_trading_metrics
from datamechbench.models import (
    AllocationRecord,
    BenchmarkResult,
    MarketOutcome,
    PaymentRecord,
    ProcurementCase,
    ProcurementInput,
    TradeCase,
    TradeInput,
)
from datamechbench.qualification import summarize_constraint_profiles
from datamechbench.registry import validate_output
from datamechbench.runner import build_registry


def procurement(payments, selected=("a", "b")):
    p = ProcurementInput(("a", "b"), {"a": D(1), "b": D(1)}, D(3), lambda ids: float(len(set(ids))))
    c = ProcurementCase("receipt-audit", p, {"a": D(1), "b": D(1)}, "submodular")
    s = build_registry().create("cgl_deterministic").spec
    o = MarketOutcome(
        selected, tuple(AllocationRecord(x, "buyer", (x,)) for x in selected), payments
    )
    return c, s, o


@pytest.mark.parametrize("payments", [(), (PaymentRecord("buyer", "a", D(1), "test"),)])
def test_missing_one_or_all_receipts_abstains_and_never_qualifies(payments):
    c, s, o = procurement(payments)
    validate_output(s, c.public, o)
    m = evaluate_procurement_metrics(c, o, s)
    for key in [
        "seller_ir_violation_count",
        "total_payment",
        "budget_violation",
        "buyer_utility",
        "seller_surplus",
    ]:
        assert not m[key].applicable
    result = BenchmarkResult(
        "test",
        "procurement",
        s.method_id,
        c.case_id,
        0,
        "completed",
        m,
        0,
        metadata={
            "benchmark_setting": "P-ADDITIVE",
            "method_family": s.family_id,
            "method_capabilities": list(s.capabilities),
        },
    )
    assert summarize_constraint_profiles([result])[0].constraint_status == "not_auditable"


def test_split_receipts_are_economically_equivalent_to_aggregated_receipt():
    split = (
        PaymentRecord("buyer", "a", D(".6"), "x"),
        PaymentRecord("buyer", "a", D(".6"), "y"),
        PaymentRecord("buyer", "b", D(1), "x"),
    )
    c, s, o = procurement(split)
    a = evaluate_procurement_metrics(c, o, s)
    _, _, grouped = procurement(
        (PaymentRecord("buyer", "a", D("1.2"), "x"), PaymentRecord("buyer", "b", D(1), "x"))
    )
    b = evaluate_procurement_metrics(c, grouped, s)
    for key in ["seller_ir_violation_count", "seller_surplus", "total_payment", "budget_violation"]:
        assert a[key] == b[key]
    assert a["seller_ir_violation_count"].value == 0


def test_explicit_zero_is_evidence_and_hidden_types_are_required():
    c, s, o = procurement(
        (PaymentRecord("buyer", "a", D(0), "free"), PaymentRecord("buyer", "b", D(1), "paid"))
    )
    assert evaluate_procurement_metrics(c, o, s)["seller_ir_violation_count"].value == 1
    zero = replace(c, true_costs={"a": D(0), "b": D(1)})
    assert evaluate_procurement_metrics(zero, o, s)["seller_ir_violation_count"].value == 0
    missing = replace(c, true_costs={"a": D(1)})
    assert not evaluate_procurement_metrics(missing, o, s)["seller_ir_violation_count"].applicable


def test_empty_paid_capability_is_zero_but_allocation_oracle_has_no_cash_claim():
    c, s, o = procurement((), selected=())
    m = evaluate_procurement_metrics(c, o, s)
    assert m["seller_ir_violation_count"].value == 0 and m["total_payment"].value == "0"
    _, _, selected = procurement(())
    oracle = build_registry().create("budget_optimum").spec
    assert not evaluate_procurement_metrics(c, selected, oracle)["total_payment"].applicable


@pytest.mark.parametrize(
    "change",
    [
        lambda o: replace(o, selected_ids=("a", "a")),
        lambda o: replace(o, allocations=(AllocationRecord("a", "buyer"),)),
        lambda o: replace(o, payments=(PaymentRecord("a", "b", D(1), "wrong-role"),)),
        lambda o: replace(
            o, allocations=(AllocationRecord("a", "buyer"), AllocationRecord("a", "buyer"))
        ),
    ],
)
def test_structural_procurement_errors_fail_both_entrypoints(change):
    c, s, o = procurement(
        (PaymentRecord("buyer", "a", D(1), "x"), PaymentRecord("buyer", "b", D(1), "x"))
    )
    o = change(o)
    with pytest.raises(ValueError):
        validate_output(s, c.public, o)
    with pytest.raises(ValueError):
        evaluate_procurement_metrics(c, o, s)


def trading():
    p = TradeInput(
        "data", ("b1", "b2"), ("s1", "s2"), {"b1": D(10), "b2": D(9)}, {"s1": D(2), "s2": D(3)}
    )
    c = TradeCase("single-unit-audit", p, p.bids, p.asks, "double_auction")
    s = build_registry().create("sbba").spec
    allocation = AllocationRecord("b1", "s1", ("data",))
    o = MarketOutcome(("b1", "s1"), (allocation,), (PaymentRecord("b1", "s1", D(3), "x"),))
    return c, s, o


@pytest.mark.parametrize(
    "change",
    [
        lambda o: replace(o, allocations=o.allocations * 2),
        lambda o: replace(
            o,
            selected_ids=("b1", "s1", "s2"),
            allocations=(o.allocations[0], AllocationRecord("b1", "s2", ("data",))),
        ),
        lambda o: replace(
            o,
            selected_ids=("b1", "b2", "s1"),
            allocations=(o.allocations[0], AllocationRecord("b2", "s1", ("data",))),
        ),
        lambda o: replace(o, allocations=(replace(o.allocations[0], quantity=D(2)),)),
        lambda o: replace(o, selected_ids=("b1",)),
        lambda o: replace(o, allocations=(AllocationRecord("s1", "b1", ("data",)),)),
    ],
)
def test_single_unit_capacity_roles_and_selection_cannot_inflate_efficiency(change):
    c, s, o = trading()
    bad = change(o)
    with pytest.raises(ValueError):
        validate_output(s, c.public, bad)
    with pytest.raises(ValueError):
        evaluate_trading_metrics(c, bad, s, o)


def test_trading_partial_cash_evidence_abstains_and_explicit_zero_is_complete():
    c, s, o = trading()
    missing = replace(o, payments=(PaymentRecord("b1", "platform", D(3), "x"),))
    for key in [
        "individual_rationality",
        "weak_budget_balance",
        "strong_budget_balance",
        "buyer_surplus",
        "seller_revenue",
    ]:
        assert not evaluate_trading_metrics(c, missing, s, o)[key].applicable
    zero = replace(
        o,
        payments=(
            PaymentRecord("b1", "platform", D(3), "x"),
            PaymentRecord("platform", "s1", D(0), "x"),
        ),
    )
    m = evaluate_trading_metrics(c, zero, s, o)
    assert m["individual_rationality"].applicable and not m["individual_rationality"].value
    assert evaluate_trading_metrics(c, o, s, o)["gain_from_trade_ratio"].value == 1


def test_external_submission_cannot_promote_partial_receipts_with_forged_metrics(
    tmp_path, monkeypatch
):
    import json

    import yaml
    from datamechbench import __version__, submission
    from datamechbench.outcomes import serialize_outcome

    c, _, o = procurement((PaymentRecord("buyer", "a", D(1), "x"),))
    monkeypatch.setattr(submission, "_case_objects", lambda: {c.case_id: ("procurement", c)})
    monkeypatch.setattr(
        submission, "_known_cases", lambda: {c.case_id: ("procurement", "P-ADDITIVE")}
    )
    metadata = dict(
        submitter="test",
        method_id="external",
        family_id="external",
        track="procurement",
        source_url="https://example.org/fixture",
        implementation_version="test",
        implementation_license="Apache-2.0",
        division="open",
        benchmark_version=__version__,
        result_schema_version="1.2",
        submission_schema_version=submission.SUBMISSION_SCHEMA_VERSION,
        environment={"python": "test"},
        supported_settings=["P-ADDITIVE"],
        seeds=[0],
    )
    (tmp_path / "submission.yaml").write_text(yaml.safe_dump(metadata))
    row = dict(
        run_id="external-test",
        track="procurement",
        method_id="external",
        case_id=c.case_id,
        seed=0,
        status="completed",
        metrics={"seller_ir_violation_count": 0, "budget_violation": False},
        outcome=serialize_outcome("procurement", o),
        runtime_seconds=0,
        error=None,
        metadata={"method_family": "external", "benchmark_setting": "P-ADDITIVE"},
        schema_version="1.2",
    )
    (tmp_path / "results.jsonl").write_text(json.dumps(row) + "\n")
    assert submission.validate_submission(tmp_path).valid
    trusted = submission.evaluate_submission(tmp_path)
    assert trusted["validation"]["valid"]
    assert not trusted["results"][0]["metrics"]["seller_ir_violation_count"]["applicable"]
    assert not trusted["results"][0]["metrics"]["budget_violation"]["applicable"]
    assert trusted["results"][0]["metadata"]["evaluator_version"] == __version__
