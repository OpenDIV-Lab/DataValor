# Commercial pricing products

DataValor's commercial pricing product binds a governed `DataProduct` to one
or more executable sales plans. Each plan states the charging basis, delivered
rights and privacy representation, service guarantees, and settlement rules.
This makes alternatives such as a buyout, subscription, query plan, and
performance fee comparable without flattening them into the same contract.

## Supported terms

| Commercial term | Representation | Execution rule |
|---|---|---|
| Buyout | `ChargingModel.BUYOUT` | one-time base price |
| Subscription | `ChargingModel.SUBSCRIPTION` | period fee, included usage, overage, and commitment discount |
| Pay as you go | `ChargingModel.USAGE` | fixed fee plus metered units |
| Tiered package | `ChargingModel.TIERED`, `UsageTier` | progressive usage bands and optional package label |
| Quality guarantee | `QualityGuarantee` | disclosed premium and bounded shortfall credit |
| Freshness premium | `FreshnessTerm` | premium while the delivered age meets the SLA and credit after a breach |
| Outcome payment | `ChargingModel.OUTCOME`, `OutcomeTerm` | success fee and share of measured incremental value, with an optional cap |
| Rights differentiation | `RightsBundle`, `rights_adjustment_rate` | plan-specific rights and an explicit adjustment; incompatible requests fail closed |
| Privacy differentiation | `PrivacyLevel`, `privacy_adjustment_rate` | delivered representation and its explicit adjustment, without assuming that privacy levels have a universal price order |

Rates are explicit contract inputs. The model does not silently infer that a
particular privacy treatment, right, or delivery mode must always be more
expensive. This keeps the price derivation inspectable and lets sellers account
for their actual transformation, compliance, exclusivity, and service costs.

## Build and compare plans for one asset

```python
from decimal import Decimal

from datavalor.core import RightsBundle, RunContext
from datavalor.data_price import (
    BillingPeriod,
    ChargingModel,
    CommercialPlan,
    CommercialPricingProduct,
    PricingScenario,
    PrivacyLevel,
    UsageTier,
)

commercial = CommercialPricingProduct(
    product,
    (
        CommercialPlan(
            "research-buyout",
            "Research snapshot",
            ChargingModel.BUYOUT,
            base_price=Decimal("12000"),
            rights=RightsBundle(purposes=("research",), commercial_use=False),
            privacy_level=PrivacyLevel.ANONYMIZED,
        ),
        CommercialPlan(
            "monthly-api",
            "Monthly API",
            ChargingModel.SUBSCRIPTION,
            base_price=Decimal("1500"),
            billing_period=BillingPeriod.MONTH,
            included_units=Decimal("10000"),
            unit_price=Decimal("0.08"),
            unit="request",
            rights=RightsBundle(purposes=("risk_modeling",), commercial_use=True),
            privacy_level=PrivacyLevel.SECURE_COMPUTE,
        ),
        CommercialPlan(
            "volume-api",
            "Enterprise volume API",
            ChargingModel.TIERED,
            base_price=Decimal("300"),
            unit="request",
            package_tier="enterprise",
            tiers=(
                UsageTier(Decimal("10000"), Decimal("0.10")),
                UsageTier(Decimal("100000"), Decimal("0.06")),
                UsageTier(None, Decimal("0.03")),
            ),
        ),
    ),
)

offers = commercial.quote_all(
    PricingScenario(usage=Decimal("25000"), billing_periods=1),
    RunContext("quote-2026-12"),
)

for row in offers.comparison_rows():
    print(row["name"], row["price"], row["effective_unit_price"])
```

Each `CommercialOffer` contains:

- an ordinary `PriceQuote` accepted by the existing market interfaces;
- named monetary components used to reproduce the total;
- effective unit price, recurrence, conditionality, privacy, package tier, and rights fields;
- short explanations and the conditions that must be measured at settlement.

`comparison_rows()` exposes a stable table shape for an API or UI. Comparisons
use the same `PricingScenario`; therefore usage, time horizon, quality, age, and
outcome assumptions are visible rather than embedded in unrelated formulas.

## Settle guarantees and outcome fees

`quote_all()` can use projected measurements. `settle()` executes the same plan
against actual measurements:

```python
settlement = commercial.settle(
    "monthly-api",
    PricingScenario(
        usage=Decimal("18000"),
        quality={"completeness": Decimal("0.97")},
        age_seconds=900,
        outcomes={"loss_reduction": Decimal("250000")},
    ),
    RunContext("settlement-2026-12"),
)

print(settlement.gross, settlement.credits, settlement.payable)
```

The settlement preserves the gross charge, each applied credit, the final
payable amount, and machine-readable failures such as
`quality_guarantee_breached`, `freshness_sla_breached`, or a missing outcome
measurement. Credits are rounded at the currency boundary and cannot reduce
the payable amount below zero.

## Existing `PricingModel` integration

Use `CommercialPricingModel(plan)` when a single plan needs to run through the
standard `PricingModel.quote(QuoteRequest, RunContext)` interface. It reads
`usage`, `billing_periods`, `quality`, `age_seconds` (or `age_days`), and
`outcomes` from `QuoteRequest.market_context`. The resulting quote names the
plan in its diagnostics and carries the plan's rights, privacy level,
explanation, and settlement conditions.
