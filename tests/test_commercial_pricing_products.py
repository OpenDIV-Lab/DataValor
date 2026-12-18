from datetime import datetime, timezone
from decimal import Decimal

import pytest

from datavalor.core import DataProduct, DataReference, RightsBundle, RunContext
from datavalor.data_price import (
    BillingPeriod,
    ChargingModel,
    CommercialPlan,
    CommercialPricingModel,
    CommercialPricingProduct,
    FreshnessTerm,
    OutcomeTerm,
    PricingScenario,
    PrivacyLevel,
    QualityGuarantee,
    QuoteRequest,
    UsageTier,
)

NOW = datetime(2026, 12, 18, tzinfo=timezone.utc)


def _product():
    return DataProduct(
        "asset-1",
        "Card transaction signals",
        DataReference("memory://transactions", "parquet"),
        "seller-1",
    )


def _rights(*, commercial=True, redistribution=False, exclusivity="non_exclusive"):
    return RightsBundle(
        purposes=("risk_modeling",),
        commercial_use=commercial,
        redistribution=redistribution,
        exclusivity=exclusivity,
        jurisdictions=("CN",),
    )


def _context(run_id="pricing"):
    return RunContext(run_id, started_at=NOW)


def test_one_asset_generates_comparable_buyout_subscription_usage_and_tiered_offers():
    plans = (
        CommercialPlan(
            "buyout",
            "Perpetual research license",
            ChargingModel.BUYOUT,
            base_price=Decimal("12000"),
            rights=_rights(),
        ),
        CommercialPlan(
            "subscription",
            "Monthly access",
            ChargingModel.SUBSCRIPTION,
            base_price=Decimal("1000"),
            billing_period=BillingPeriod.MONTH,
            included_units=Decimal("100"),
            unit_price=Decimal("3"),
            unit="k_records",
            rights=_rights(),
        ),
        CommercialPlan(
            "usage",
            "Query on demand",
            ChargingModel.USAGE,
            base_price=Decimal("100"),
            unit_price=Decimal("5"),
            unit="query",
            rights=_rights(commercial=False),
        ),
        CommercialPlan(
            "tiered",
            "Enterprise volume",
            ChargingModel.TIERED,
            base_price=Decimal("50"),
            unit="query",
            package_tier="enterprise",
            tiers=(UsageTier(Decimal("100"), Decimal("4")), UsageTier(None, Decimal("2"))),
            rights=_rights(),
        ),
    )
    product = CommercialPricingProduct(_product(), plans)
    scenario = PricingScenario(usage=Decimal("150"), billing_periods=2)

    offer_set = product.quote_all(scenario, _context())
    by_id = {offer.plan_id: offer for offer in offer_set.offers}

    assert by_id["buyout"].quote.price.amount == Decimal("12000.00")
    assert by_id["subscription"].quote.price.amount == Decimal("2000.00")
    assert by_id["usage"].quote.price.amount == Decimal("850.00")
    assert by_id["tiered"].quote.price.amount == Decimal("550.00")
    assert by_id["tiered"].charge_components["tier_1_charge"] == Decimal("100")
    assert all(offer.explanation for offer in offer_set.offers)

    rows = offer_set.comparison_rows()
    assert {row["charging_model"] for row in rows} == {
        "buyout",
        "subscription",
        "usage",
        "tiered",
    }
    assert next(row for row in rows if row["plan_id"] == "usage")["effective_unit_price"] == Decimal("5.67")
    assert next(row for row in rows if row["plan_id"] == "subscription")["recurring"] is True
    assert all(
        sum(offer.charge_components.values(), Decimal("0")) == offer.quote.price.amount
        for offer in offer_set.offers
    )

    adapter_quote = CommercialPricingModel(plans[1]).quote(
        QuoteRequest(
            _product(),
            rights=plans[1].rights,
            market_context={"usage": 250, "billing_periods": 2},
        ),
        _context("adapter"),
    )
    assert adapter_quote.price.amount == Decimal("2150.00")
    assert adapter_quote.diagnostics["plan_id"] == "subscription"


def test_quality_guarantee_and_freshness_premium_have_executable_settlement_rules():
    plan = CommercialPlan(
        "assured",
        "Assured daily feed",
        ChargingModel.SUBSCRIPTION,
        base_price=Decimal("1000"),
        billing_period=BillingPeriod.MONTH,
        rights=_rights(),
        quality_guarantee=QualityGuarantee(
            "completeness",
            minimum=Decimal("0.95"),
            premium_rate=Decimal("0.10"),
            shortfall_credit_rate=Decimal("2"),
            maximum_credit_rate=Decimal("0.40"),
        ),
        freshness=FreshnessTerm(
            maximum_age_seconds=3600,
            premium_rate=Decimal("0.20"),
            breach_credit_rate=Decimal("0.15"),
        ),
    )
    product = CommercialPricingProduct(_product(), (plan,))
    projected = PricingScenario(
        quality={"completeness": Decimal("0.98")},
        age_seconds=1800,
    )
    offer = product.quote_all(projected, _context()).offers[0]

    assert offer.quote.price.amount == Decimal("1320.00")
    assert offer.charge_components["quality_guarantee_premium"] == Decimal("100.0")
    assert offer.charge_components["freshness_premium"] == Decimal("220.000")

    settlement = product.settle(
        "assured",
        PricingScenario(
            quality={"completeness": Decimal("0.85")},
            age_seconds=7200,
        ),
        _context("settlement"),
    )
    assert settlement.gross.amount == Decimal("1100.00")
    assert settlement.credits["quality_shortfall"] == Decimal("220.00")
    assert settlement.credits["freshness_breach"] == Decimal("165.00")
    assert settlement.payable.amount == Decimal("715.00")
    assert {item.code for item in settlement.failures} == {
        "quality_guarantee_breached",
        "freshness_sla_breached",
    }


def test_outcome_based_plan_prices_success_fee_and_incremental_value_share():
    plan = CommercialPlan(
        "performance",
        "Fraud reduction performance fee",
        ChargingModel.OUTCOME,
        base_price=Decimal("200"),
        rights=_rights(),
        outcome=OutcomeTerm(
            metric="fraud_loss_reduction",
            target=Decimal("10000"),
            baseline=Decimal("0"),
            success_fee=Decimal("500"),
            value_share_rate=Decimal("0.10"),
            maximum_variable_fee=Decimal("2000"),
        ),
    )
    product = CommercialPricingProduct(_product(), (plan,))

    below = product.quote_all(
        PricingScenario(outcomes={"fraud_loss_reduction": Decimal("5000")}),
        _context("below"),
    ).offers[0]
    success = product.quote_all(
        PricingScenario(outcomes={"fraud_loss_reduction": Decimal("15000")}),
        _context("success"),
    ).offers[0]

    assert below.quote.price.amount == Decimal("700.00")
    assert below.charge_components["outcome_success_fee"] == Decimal("0")
    assert success.quote.price.amount == Decimal("2200.00")
    assert success.charge_components["outcome_success_fee"] == Decimal("500")
    assert success.charge_components["outcome_value_share"] == Decimal("1500.00")
    assert success.conditional is True


def test_rights_and_privacy_are_explicit_comparable_price_dimensions():
    research = CommercialPlan(
        "research",
        "Anonymized research",
        ChargingModel.BUYOUT,
        base_price=Decimal("1000"),
        rights=_rights(commercial=False),
        privacy_level=PrivacyLevel.ANONYMIZED,
        privacy_adjustment_rate=Decimal("0.10"),
    )
    exclusive = CommercialPlan(
        "exclusive",
        "Exclusive commercial",
        ChargingModel.BUYOUT,
        base_price=Decimal("1000"),
        rights=_rights(commercial=True, redistribution=True, exclusivity="exclusive"),
        rights_adjustment_rate=Decimal("0.50"),
        privacy_level=PrivacyLevel.PSEUDONYMIZED,
    )
    product = CommercialPricingProduct(_product(), (research, exclusive))
    offers = product.quote_all(PricingScenario(), _context()).offers

    assert offers[0].quote.price.amount == Decimal("1100.00")
    assert offers[1].quote.price.amount == Decimal("1500.00")
    rows = {row["plan_id"]: row for row in product.quote_all(PricingScenario(), _context()).comparison_rows()}
    assert rows["research"]["privacy_level"] == "anonymized"
    assert rows["exclusive"]["commercial_use"] is True
    assert rows["exclusive"]["redistribution"] is True

    requested = _rights(commercial=True)
    model = CommercialPricingModel(research)
    with pytest.raises(ValueError, match="rights"):
        model.quote(QuoteRequest(_product(), rights=requested), _context())


def test_plan_validation_rejects_incomplete_or_ambiguous_commercial_terms():
    with pytest.raises(ValueError, match="unit_price"):
        CommercialPlan("usage", "Usage", ChargingModel.USAGE)
    with pytest.raises(ValueError, match="tiers"):
        CommercialPlan("tiered", "Tiered", ChargingModel.TIERED)
    with pytest.raises(ValueError, match="outcome"):
        CommercialPlan("outcome", "Outcome", ChargingModel.OUTCOME)
    with pytest.raises(ValueError, match="strictly increasing"):
        CommercialPlan(
            "bad-tier",
            "Bad tier",
            ChargingModel.TIERED,
            tiers=(UsageTier(Decimal("100"), Decimal("2")), UsageTier(Decimal("50"), Decimal("1"))),
        )

    plan = CommercialPlan("buyout", "Buyout", ChargingModel.BUYOUT)
    with pytest.raises(ValueError, match="unique"):
        CommercialPricingProduct(_product(), (plan, plan))
