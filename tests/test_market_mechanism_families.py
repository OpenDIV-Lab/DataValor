from decimal import Decimal

from datavalor.core import DataProduct, DataReference, RunContext
from datavalor.data_price import (
    AlternatingOffersBargainingMechanism,
    Ask,
    Bid,
    CombinatorialProcurementMechanism,
    ContributionRevenueSharingMechanism,
    DynamicPostedPriceMechanism,
    MarketMechanismSuite,
    MechanismFamily,
    Money,
    MultiAttributeMatchingMechanism,
    PricingRequest,
    default_market_mechanism_suite,
)


def _product(product_id, **metadata):
    return DataProduct(
        product_id,
        product_id,
        DataReference(f"memory://{product_id}", "parquet"),
        f"owner-{product_id}",
        metadata=metadata,
    )


def _bid(bid_id, buyer, products, amount, quantity=1, **constraints):
    return Bid(
        bid_id,
        buyer,
        tuple(products),
        Money(Decimal(str(amount))),
        Decimal(str(quantity)),
        constraints=constraints,
    )


def _ask(ask_id, seller, products, reserve, quantity=1, **metadata):
    return Ask(
        ask_id,
        seller,
        tuple(products),
        Money(Decimal(str(reserve))),
        Decimal(str(quantity)),
        metadata=metadata,
    )


def test_default_suite_systematically_covers_nine_market_mechanism_families():
    suite = default_market_mechanism_suite()

    assert set(suite.families()) == set(MechanismFamily)
    assert len(suite.names()) == 9
    assert suite.configuration("posted_price").parameters["price"] == Decimal("50")
    assert suite.configuration("double_market").complexity == "O((b+s) log(b+s))"


def test_every_family_returns_the_same_auditable_report_contract():
    suite = default_market_mechanism_suite()
    product = _product("p", quality=Decimal("0.9"), freshness=Decimal("0.8"))
    bids = (
        _bid("b1", "buyer-1", ("p",), 100),
        _bid("b2", "buyer-2", ("p",), 80),
    )
    asks = (
        _ask("a1", "seller-1", ("p",), 30, quality=Decimal("0.9")),
        _ask("a2", "seller-2", ("p",), 60, quality=Decimal("0.7")),
    )
    common = PricingRequest(
        (product,),
        bids=bids,
        asks=asks,
        supply={"p": Decimal("2")},
        market_context={
            "budget": Decimal("100"),
            "buyer_id": "procurement-buyer",
            "ask_values": {"a1": 70, "a2": 50},
            "contributions": {"seller-1": 3, "seller-2": 1},
            "total_revenue": 100,
        },
    )

    reports = tuple(
        suite.run(name, common, RunContext(f"run-{name}")) for name in suite.names()
    )

    assert {report.configuration.family for report in reports} == set(MechanismFamily)
    for report in reports:
        assert report.configuration.mechanism_id
        assert report.configuration.runtime_parameters["budget"] == Decimal("100")
        assert report.payments == report.outcome.payments
        assert report.welfare is not None
        assert report.revenue.buyer_payments_by_currency is not None
        assert 0 <= report.fairness.participant_coverage <= 1
        assert report.computational_cost.elapsed_seconds >= 0
        assert report.computational_cost.work_units >= 0
        assert report.computational_cost.complexity


def test_combinatorial_procurement_maximizes_value_under_budget_without_overlap():
    products = (_product("a"), _product("b"))
    asks = (
        _ask("only-a", "s1", ("a",), 60),
        _ask("only-b", "s2", ("b",), 50),
        _ask("bundle", "s3", ("a", "b"), 90),
    )
    request = PricingRequest(
        products,
        asks=asks,
        market_context={
            "budget": 100,
            "buyer_id": "buyer",
            "ask_values": {"only-a": 100, "only-b": 80, "bundle": 160},
        },
    )

    outcome = CombinatorialProcurementMechanism().price(request, RunContext("bundle"))

    assert [payment.payee_id for payment in outcome.payments] == ["s3"]
    assert outcome.payments[0].amount.amount == Decimal("90")
    assert outcome.welfare == Decimal("70")
    assert outcome.diagnostics["selection_mode"] == "exact"
    assert Decimal(outcome.diagnostics["spent"]) <= Decimal("100")


def test_multi_attribute_matching_filters_constraints_and_clears_midpoint_payment():
    products = (
        _product("premium", quality=0.95, freshness=0.9, rights_fit=1),
        _product("cheap", quality=0.5, freshness=1, rights_fit=1),
    )
    request = PricingRequest(
        products,
        bids=(
            _bid(
                "bid",
                "buyer",
                ("premium", "cheap"),
                100,
                min_quality=0.8,
            ),
        ),
        asks=(
            _ask("premium-ask", "premium-seller", ("premium",), 60, reputation=0.8),
            _ask("cheap-ask", "cheap-seller", ("cheap",), 10, reputation=1),
        ),
    )

    outcome = MultiAttributeMatchingMechanism().price(request, RunContext("matching"))

    assert outcome.allocations[0].product_ids == ("premium",)
    assert outcome.payments[0].amount.amount == Decimal("80")
    assert outcome.welfare == Decimal("40")
    assert Decimal(outcome.allocations[0].metadata["match_score"]) > 0


def test_bargaining_reaches_a_traceable_agreement_or_reports_no_deal():
    request = PricingRequest(
        (_product("p"),),
        bids=(_bid("bid", "buyer", ("p",), 100),),
        asks=(_ask("ask", "seller", ("p",), 40),),
    )
    mechanism = AlternatingOffersBargainingMechanism(
        maximum_rounds=5,
        buyer_concession_rate=Decimal("0.2"),
        seller_concession_rate=Decimal("0.2"),
    )

    outcome = mechanism.price(request, RunContext("bargain"))

    assert outcome.diagnostics["agreement"] is True
    assert outcome.diagnostics["rounds"] == 3
    assert outcome.payments[0].amount.amount == Decimal("70")
    assert len(outcome.diagnostics["offer_trace"]) == 3

    no_deal = AlternatingOffersBargainingMechanism(maximum_rounds=1).price(
        request, RunContext("no-deal")
    )
    assert not no_deal.payments
    assert no_deal.diagnostics["agreement"] is False


def test_revenue_sharing_reconciles_and_dynamic_posted_price_updates_between_rounds():
    request = PricingRequest(
        (_product("p"),),
        bids=(_bid("bid", "buyer", ("p",), 100),),
        asks=(
            _ask("a", "seller-a", ("p",), 20),
            _ask("b", "seller-b", ("p",), 20),
        ),
        market_context={
            "total_revenue": 100,
            "contributions": {"seller-a": 3, "seller-b": 1},
        },
    )
    shared = ContributionRevenueSharingMechanism().price(request, RunContext("share"))
    assert {payment.payee_id: payment.amount.amount for payment in shared.payments} == {
        "seller-a": Decimal("75.00"),
        "seller-b": Decimal("25.00"),
    }
    assert sum(payment.amount.amount for payment in shared.payments) == Decimal("100.00")

    dynamic = DynamicPostedPriceMechanism(
        initial_price=50,
        learning_rate=Decimal("0.2"),
        target_acceptance=Decimal("0.5"),
    )
    first = dynamic.price(request, RunContext("round-1"))
    second = dynamic.price(request, RunContext("round-2"))
    assert first.payments[0].amount.amount == Decimal("50")
    assert second.payments[0].amount.amount == Decimal("55.00")
    assert second.diagnostics["round"] == 2
    assert Decimal(second.diagnostics["next_price"]) > Decimal("55")


def test_suite_can_be_extended_without_changing_the_report_schema():
    suite = MarketMechanismSuite()
    suite.register(
        "custom_dynamic",
        DynamicPostedPriceMechanism(initial_price=20),
        MechanismFamily.DYNAMIC,
        parameters={"initial_price": 20},
        complexity="O(b log b)",
        assumptions=("one posted product",),
    )
    request = PricingRequest(
        (_product("p"),),
        bids=(_bid("b", "buyer", ("p",), 30),),
        asks=(_ask("a", "seller", ("p",), 10),),
    )

    report = suite.run("custom_dynamic", request, RunContext("custom"))

    assert report.configuration.parameters["initial_price"] == 20
    assert report.configuration.assumptions == ("one posted product",)
    assert report.payments[0].amount.amount == Decimal("20")
