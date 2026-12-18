"""Executable commercial plans for data products.

This module turns individual price formulas into contract-like offers.  A plan
states how a product is charged, which rights and privacy representation are
delivered, and how quality, freshness, or realized outcomes affect settlement.
The resulting offers still use :class:`PriceQuote`, so they can enter the
existing DataValor market and transaction interfaces.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from typing import Any, Mapping

from datavalor.core import ActorProfile, ComponentSpec, DataProduct, RightsBundle, RunContext

from .interfaces import PricingModel
from .models import Money, PriceQuote, QuoteRequest

_CENT = Decimal("0.01")


def _decimal(value: Any, *, name: str, minimum: Decimal | None = None) -> Decimal:
    try:
        result = Decimal(str(value))
    except Exception as exc:
        raise ValueError(f"{name} must be numeric") from exc
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if minimum is not None and result < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return result


def _money(value: Decimal, currency: str) -> Money:
    return Money(max(Decimal("0"), value).quantize(_CENT, rounding=ROUND_HALF_UP), currency)


class ChargingModel(str, Enum):
    """Commercial charging basis of a plan."""

    BUYOUT = "buyout"
    SUBSCRIPTION = "subscription"
    USAGE = "usage"
    TIERED = "tiered"
    OUTCOME = "outcome"


class BillingPeriod(str, Enum):
    """Recurring billing interval disclosed by subscription plans."""

    DAY = "day"
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"


class PrivacyLevel(str, Enum):
    """Delivered privacy representation, without assuming a universal price order."""

    IDENTIFIABLE = "identifiable"
    PSEUDONYMIZED = "pseudonymized"
    ANONYMIZED = "anonymized"
    AGGREGATED = "aggregated"
    DIFFERENTIAL_PRIVACY = "differential_privacy"
    SECURE_COMPUTE = "secure_compute"


@dataclass(frozen=True)
class UsageTier:
    """Progressive usage band; ``up_to=None`` denotes the final open band."""

    up_to: Decimal | None
    unit_price: Decimal

    def __post_init__(self) -> None:
        if self.up_to is not None:
            object.__setattr__(
                self,
                "up_to",
                _decimal(self.up_to, name="tier up_to", minimum=Decimal("0")),
            )
            if self.up_to == 0:
                raise ValueError("tier up_to must be positive")
        object.__setattr__(
            self,
            "unit_price",
            _decimal(self.unit_price, name="tier unit_price", minimum=Decimal("0")),
        )


@dataclass(frozen=True)
class QualityGuarantee:
    """Quality SLA with a deterministic shortfall-credit formula."""

    metric: str
    minimum: Decimal
    premium_rate: Decimal = Decimal("0")
    shortfall_credit_rate: Decimal = Decimal("1")
    maximum_credit_rate: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        if not self.metric.strip():
            raise ValueError("quality guarantee metric must not be empty")
        for name in (
            "minimum",
            "premium_rate",
            "shortfall_credit_rate",
            "maximum_credit_rate",
        ):
            object.__setattr__(
                self,
                name,
                _decimal(getattr(self, name), name=name, minimum=Decimal("0")),
            )
        if self.maximum_credit_rate > 1:
            raise ValueError("maximum_credit_rate must not exceed 1")


@dataclass(frozen=True)
class FreshnessTerm:
    """Maximum delivered age, its premium, and the credit for an SLA breach."""

    maximum_age_seconds: int
    premium_rate: Decimal = Decimal("0")
    breach_credit_rate: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        if self.maximum_age_seconds < 0:
            raise ValueError("maximum_age_seconds must be non-negative")
        for name in ("premium_rate", "breach_credit_rate"):
            object.__setattr__(
                self,
                name,
                _decimal(getattr(self, name), name=name, minimum=Decimal("0")),
            )
        if self.breach_credit_rate > 1:
            raise ValueError("breach_credit_rate must not exceed 1")


@dataclass(frozen=True)
class OutcomeTerm:
    """Result-linked fee based on a named, observable outcome metric."""

    metric: str
    target: Decimal
    baseline: Decimal = Decimal("0")
    success_fee: Decimal = Decimal("0")
    value_share_rate: Decimal = Decimal("0")
    maximum_variable_fee: Decimal | None = None

    def __post_init__(self) -> None:
        if not self.metric.strip():
            raise ValueError("outcome metric must not be empty")
        for name in ("target", "baseline"):
            object.__setattr__(self, name, _decimal(getattr(self, name), name=name))
        for name in ("success_fee", "value_share_rate"):
            object.__setattr__(
                self,
                name,
                _decimal(getattr(self, name), name=name, minimum=Decimal("0")),
            )
        if self.value_share_rate > 1:
            raise ValueError("value_share_rate must not exceed 1")
        if self.maximum_variable_fee is not None:
            object.__setattr__(
                self,
                "maximum_variable_fee",
                _decimal(
                    self.maximum_variable_fee,
                    name="maximum_variable_fee",
                    minimum=Decimal("0"),
                ),
            )


@dataclass(frozen=True)
class PricingScenario:
    """Usage and observed service conditions used to quote or settle a plan."""

    usage: Decimal = Decimal("0")
    billing_periods: int = 1
    quality: Mapping[str, Decimal] = field(default_factory=dict)
    age_seconds: int | None = None
    outcomes: Mapping[str, Decimal] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "usage",
            _decimal(self.usage, name="usage", minimum=Decimal("0")),
        )
        if isinstance(self.billing_periods, bool) or not isinstance(self.billing_periods, int):
            raise ValueError("billing_periods must be an integer")
        if self.billing_periods < 1:
            raise ValueError("billing_periods must be positive")
        if self.age_seconds is not None and self.age_seconds < 0:
            raise ValueError("age_seconds must be non-negative")
        object.__setattr__(
            self,
            "quality",
            {
                str(name): _decimal(value, name=f"quality[{name}]")
                for name, value in self.quality.items()
            },
        )
        object.__setattr__(
            self,
            "outcomes",
            {
                str(name): _decimal(value, name=f"outcomes[{name}]")
                for name, value in self.outcomes.items()
            },
        )

    @classmethod
    def from_market_context(cls, context: Mapping[str, Any]) -> PricingScenario:
        """Build the typed scenario accepted by the generic PricingModel adapter."""
        age = context.get("age_seconds")
        if age is None and context.get("age_days") is not None:
            age = int(float(context["age_days"]) * 86400)
        quality = context.get("quality", {})
        outcomes = context.get("outcomes", {})
        raw_periods = _decimal(
            context.get("billing_periods", 1),
            name="billing_periods",
            minimum=Decimal("1"),
        )
        if raw_periods != raw_periods.to_integral_value():
            raise ValueError("billing_periods must be an integer")
        return cls(
            usage=context.get("usage", context.get("records", 0)),
            billing_periods=int(raw_periods),
            quality=quality if isinstance(quality, Mapping) else {},
            age_seconds=None if age is None else int(age),
            outcomes=outcomes if isinstance(outcomes, Mapping) else {},
        )

    def to_market_context(self) -> dict[str, Any]:
        return {
            "usage": self.usage,
            "billing_periods": self.billing_periods,
            "quality": self.quality,
            "age_seconds": self.age_seconds,
            "outcomes": self.outcomes,
        }


@dataclass(frozen=True)
class CommercialPlan:
    """One executable commercial option for a data product."""

    plan_id: str
    name: str
    charging_model: ChargingModel
    currency: str = "CNY"
    base_price: Decimal = Decimal("0")
    billing_period: BillingPeriod | None = None
    included_units: Decimal = Decimal("0")
    unit_price: Decimal | None = None
    unit: str | None = None
    tiers: tuple[UsageTier, ...] = ()
    package_tier: str | None = None
    commitment_discount_rate: Decimal = Decimal("0")
    rights: RightsBundle = field(default_factory=RightsBundle)
    rights_adjustment_rate: Decimal = Decimal("0")
    privacy_level: PrivacyLevel = PrivacyLevel.IDENTIFIABLE
    privacy_adjustment_rate: Decimal = Decimal("0")
    quality_guarantee: QualityGuarantee | None = None
    freshness: FreshnessTerm | None = None
    outcome: OutcomeTerm | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.plan_id.strip() or not self.name.strip():
            raise ValueError("plan_id and name must not be empty")
        if not self.currency.strip():
            raise ValueError("currency must not be empty")
        if not isinstance(self.charging_model, ChargingModel):
            object.__setattr__(self, "charging_model", ChargingModel(str(self.charging_model)))
        if self.billing_period is not None and not isinstance(self.billing_period, BillingPeriod):
            object.__setattr__(self, "billing_period", BillingPeriod(str(self.billing_period)))
        if not isinstance(self.privacy_level, PrivacyLevel):
            object.__setattr__(self, "privacy_level", PrivacyLevel(str(self.privacy_level)))
        for name in (
            "base_price",
            "included_units",
            "commitment_discount_rate",
            "rights_adjustment_rate",
            "privacy_adjustment_rate",
        ):
            object.__setattr__(
                self,
                name,
                _decimal(getattr(self, name), name=name, minimum=Decimal("0")),
            )
        if self.unit_price is not None:
            object.__setattr__(
                self,
                "unit_price",
                _decimal(self.unit_price, name="unit_price", minimum=Decimal("0")),
            )
        if self.commitment_discount_rate > 1:
            raise ValueError("commitment_discount_rate must not exceed 1")
        if self.charging_model is ChargingModel.SUBSCRIPTION and self.billing_period is None:
            raise ValueError("subscription plans require billing_period")
        if self.charging_model in {ChargingModel.USAGE, ChargingModel.SUBSCRIPTION}:
            if self.unit_price is None:
                if self.charging_model is ChargingModel.USAGE:
                    raise ValueError("usage plans require unit_price")
                object.__setattr__(self, "unit_price", Decimal("0"))
        if self.charging_model is ChargingModel.TIERED:
            self._validate_tiers()
        elif self.tiers:
            raise ValueError("tiers are only valid for tiered plans")
        if self.charging_model is ChargingModel.OUTCOME and self.outcome is None:
            raise ValueError("outcome plans require outcome terms")
        if self.outcome is not None and self.charging_model is not ChargingModel.OUTCOME:
            raise ValueError("outcome terms are only valid for outcome plans")

    def _validate_tiers(self) -> None:
        if not self.tiers:
            raise ValueError("tiered plans require tiers")
        finite_bounds = [tier.up_to for tier in self.tiers if tier.up_to is not None]
        if any(left >= right for left, right in zip(finite_bounds, finite_bounds[1:])):
            raise ValueError("tier bounds must be strictly increasing")
        if any(tier.up_to is None for tier in self.tiers[:-1]) or self.tiers[-1].up_to is not None:
            raise ValueError("tiered plans require one final open-ended tier")


@dataclass(frozen=True)
class CommercialOffer:
    """Quote plus comparable terms and its human-readable derivation."""

    plan_id: str
    plan_name: str
    charging_model: ChargingModel
    quote: PriceQuote
    charge_components: Mapping[str, Decimal]
    effective_unit_price: Decimal | None
    recurring: bool
    conditional: bool
    privacy_level: PrivacyLevel
    package_tier: str | None
    explanation: tuple[str, ...]
    conditions: tuple[str, ...]


@dataclass(frozen=True)
class PricingFailure:
    code: str
    message: str
    observed: Decimal | int | None = None
    promised: Decimal | int | None = None


@dataclass(frozen=True)
class CommercialSettlement:
    """Auditable payable amount after contractual credits."""

    plan_id: str
    gross: Money
    credits: Mapping[str, Decimal]
    payable: Money
    failures: tuple[PricingFailure, ...]
    diagnostics: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CommercialOfferSet:
    """Alternative offers generated for one asset under one scenario."""

    product_id: str
    scenario: PricingScenario
    offers: tuple[CommercialOffer, ...]

    def comparison_rows(self) -> tuple[Mapping[str, Any], ...]:
        """Return stable fields suitable for a table, API response, or UI."""
        rows = []
        for offer in self.offers:
            rights = offer.quote.rights or RightsBundle()
            rows.append(
                {
                    "plan_id": offer.plan_id,
                    "name": offer.plan_name,
                    "charging_model": offer.charging_model.value,
                    "price": offer.quote.price.amount,
                    "currency": offer.quote.price.currency,
                    "effective_unit_price": offer.effective_unit_price,
                    "recurring": offer.recurring,
                    "conditional": offer.conditional,
                    "package_tier": offer.package_tier,
                    "privacy_level": offer.privacy_level.value,
                    "commercial_use": rights.commercial_use,
                    "redistribution": rights.redistribution,
                    "exclusivity": rights.exclusivity,
                }
            )
        return tuple(rows)


class CommercialPricingModel(PricingModel):
    """Adapter that executes one :class:`CommercialPlan` as a PricingModel."""

    def __init__(self, plan: CommercialPlan):
        self.plan = plan

    @property
    def spec(self) -> ComponentSpec:
        return ComponentSpec(
            "pricing.commercial_product",
            "1.0.0",
            "data_price",
            "pricing_model",
            capabilities=(
                "buyout",
                "subscription",
                "usage",
                "tiered",
                "quality_guarantee",
                "freshness",
                "outcome",
                "rights",
                "privacy",
            ),
        )

    def quote(self, request: QuoteRequest, context: RunContext) -> PriceQuote:
        return self.offer(
            request,
            PricingScenario.from_market_context(request.market_context),
            context,
        ).quote

    def offer(
        self,
        request: QuoteRequest,
        scenario: PricingScenario,
        context: RunContext,
    ) -> CommercialOffer:
        if request.rights is not None and not _rights_cover(self.plan.rights, request.rights):
            raise ValueError("requested rights are not covered by the commercial plan")
        components, explanation, conditions = _price_plan(self.plan, scenario)
        total = sum(components.values(), Decimal("0"))
        price = _money(total, self.plan.currency)
        effective = (
            (price.amount / scenario.usage).quantize(_CENT, rounding=ROUND_HALF_UP)
            if scenario.usage > 0
            else None
        )
        valid_seconds = request.market_context.get("valid_seconds")
        valid_until = (
            context.started_at + timedelta(seconds=max(0, int(valid_seconds)))
            if valid_seconds is not None
            else None
        )
        quote = PriceQuote(
            f"commercial-{self.plan.plan_id}-{context.run_id}",
            request.product.product_id,
            price,
            self.spec.name,
            request.buyer.actor_id if request.buyer else None,
            self.plan.rights,
            valid_until,
            components,
            {
                "run_id": context.run_id,
                "plan_id": self.plan.plan_id,
                "plan_name": self.plan.name,
                "charging_model": self.plan.charging_model.value,
                "billing_period": (
                    self.plan.billing_period.value if self.plan.billing_period else None
                ),
                "unit": self.plan.unit,
                "package_tier": self.plan.package_tier,
                "privacy_level": self.plan.privacy_level.value,
                "explanation": tuple(explanation),
                "conditions": tuple(conditions),
            },
        )
        return CommercialOffer(
            self.plan.plan_id,
            self.plan.name,
            self.plan.charging_model,
            quote,
            components,
            effective,
            self.plan.charging_model is ChargingModel.SUBSCRIPTION,
            bool(self.plan.outcome or self.plan.quality_guarantee or self.plan.freshness),
            self.plan.privacy_level,
            self.plan.package_tier,
            tuple(explanation),
            tuple(conditions),
        )


@dataclass(frozen=True)
class CommercialPricingProduct:
    """A data asset and the alternative commercial plans available for it."""

    product: DataProduct
    plans: tuple[CommercialPlan, ...]

    def __post_init__(self) -> None:
        if not self.plans:
            raise ValueError("a commercial pricing product requires at least one plan")
        identifiers = tuple(plan.plan_id for plan in self.plans)
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("commercial plan IDs must be unique within a product")

    def quote_all(
        self,
        scenario: PricingScenario,
        context: RunContext,
        *,
        buyer: ActorProfile | None = None,
    ) -> CommercialOfferSet:
        offers = []
        for plan in self.plans:
            request = QuoteRequest(
                self.product,
                buyer=buyer,
                rights=plan.rights,
                market_context=scenario.to_market_context(),
            )
            offers.append(CommercialPricingModel(plan).offer(request, scenario, context))
        return CommercialOfferSet(self.product.product_id, scenario, tuple(offers))

    def settle(
        self,
        plan_id: str,
        actual: PricingScenario,
        context: RunContext,
        *,
        buyer: ActorProfile | None = None,
    ) -> CommercialSettlement:
        plan = self._plan(plan_id)
        request = QuoteRequest(
            self.product,
            buyer=buyer,
            rights=plan.rights,
            market_context=actual.to_market_context(),
        )
        offer = CommercialPricingModel(plan).offer(request, actual, context)
        gross = offer.quote.price
        failures: list[PricingFailure] = []
        requested_credits: list[tuple[str, Decimal]] = []
        if plan.quality_guarantee is not None:
            guarantee = plan.quality_guarantee
            observed = actual.quality.get(guarantee.metric)
            if observed is None:
                failures.append(
                    PricingFailure(
                        "quality_measurement_missing",
                        f"quality metric {guarantee.metric!r} was not supplied",
                        promised=guarantee.minimum,
                    )
                )
            elif observed < guarantee.minimum:
                credit_rate = min(
                    guarantee.maximum_credit_rate,
                    (guarantee.minimum - observed) * guarantee.shortfall_credit_rate,
                )
                requested_credits.append(("quality_shortfall", gross.amount * credit_rate))
                failures.append(
                    PricingFailure(
                        "quality_guarantee_breached",
                        f"{guarantee.metric} fell below its guaranteed minimum",
                        observed,
                        guarantee.minimum,
                    )
                )
        if plan.freshness is not None:
            if actual.age_seconds is None:
                failures.append(
                    PricingFailure(
                        "freshness_measurement_missing",
                        "delivered data age was not supplied",
                        promised=plan.freshness.maximum_age_seconds,
                    )
                )
            elif actual.age_seconds > plan.freshness.maximum_age_seconds:
                requested_credits.append(
                    ("freshness_breach", gross.amount * plan.freshness.breach_credit_rate)
                )
                failures.append(
                    PricingFailure(
                        "freshness_sla_breached",
                        "delivered data exceeded the maximum promised age",
                        actual.age_seconds,
                        plan.freshness.maximum_age_seconds,
                    )
                )
        if plan.outcome is not None and plan.outcome.metric not in actual.outcomes:
            failures.append(
                PricingFailure(
                    "outcome_measurement_missing",
                    f"outcome metric {plan.outcome.metric!r} was not supplied",
                    promised=plan.outcome.target,
                )
            )
        credits: dict[str, Decimal] = {}
        remaining = gross.amount
        for name, amount in requested_credits:
            applied = min(remaining, max(Decimal("0"), amount)).quantize(
                _CENT, rounding=ROUND_HALF_UP
            )
            credits[name] = applied
            remaining -= applied
        return CommercialSettlement(
            plan_id,
            gross,
            credits,
            _money(remaining, gross.currency),
            tuple(failures),
            {
                "product_id": self.product.product_id,
                "run_id": context.run_id,
                "charging_model": plan.charging_model.value,
                "gross_components": offer.charge_components,
            },
        )

    def _plan(self, plan_id: str) -> CommercialPlan:
        for plan in self.plans:
            if plan.plan_id == plan_id:
                return plan
        raise KeyError(f"unknown commercial plan: {plan_id}")


def _price_plan(
    plan: CommercialPlan,
    scenario: PricingScenario,
) -> tuple[dict[str, Decimal], list[str], list[str]]:
    components: dict[str, Decimal] = {}
    explanation: list[str] = []
    conditions: list[str] = []
    if plan.charging_model is ChargingModel.BUYOUT:
        components["buyout_price"] = plan.base_price
        explanation.append(f"one-time buyout: {plan.base_price} {plan.currency}")
    elif plan.charging_model is ChargingModel.SUBSCRIPTION:
        period_fee = plan.base_price * Decimal(scenario.billing_periods)
        discount = period_fee * plan.commitment_discount_rate
        included = plan.included_units * Decimal(scenario.billing_periods)
        overage = max(Decimal("0"), scenario.usage - included)
        overage_charge = overage * (plan.unit_price or Decimal("0"))
        components.update(
            {
                "subscription_fee": period_fee,
                "commitment_discount": -discount,
                "overage_charge": overage_charge,
            }
        )
        explanation.append(
            f"{scenario.billing_periods} {plan.billing_period.value} period(s) at "
            f"{plan.base_price} {plan.currency}"
        )
        explanation.append(f"{included} included {plan.unit or 'unit'}(s); {overage} overage")
    elif plan.charging_model is ChargingModel.USAGE:
        usage_charge = scenario.usage * (plan.unit_price or Decimal("0"))
        components.update({"fixed_fee": plan.base_price, "usage_charge": usage_charge})
        explanation.append(
            f"{scenario.usage} {plan.unit or 'unit'}(s) at {plan.unit_price} {plan.currency}"
        )
    elif plan.charging_model is ChargingModel.TIERED:
        components["fixed_fee"] = plan.base_price
        billable = max(Decimal("0"), scenario.usage - plan.included_units)
        previous = Decimal("0")
        remaining = billable
        for index, tier in enumerate(plan.tiers):
            quantity = (
                remaining
                if tier.up_to is None
                else min(remaining, max(Decimal("0"), tier.up_to - previous))
            )
            charge = quantity * tier.unit_price
            components[f"tier_{index}_charge"] = charge
            if quantity > 0:
                explanation.append(
                    f"tier {index + 1}: {quantity} {plan.unit or 'unit'}(s) at "
                    f"{tier.unit_price} {plan.currency}"
                )
            remaining -= quantity
            if tier.up_to is not None:
                previous = tier.up_to
            if remaining <= 0:
                break
    else:
        components["base_fee"] = plan.base_price
        outcome = plan.outcome
        assert outcome is not None
        observed = scenario.outcomes.get(outcome.metric)
        if observed is None:
            components["outcome_success_fee"] = Decimal("0")
            components["outcome_value_share"] = Decimal("0")
            conditions.append(f"variable fee requires observed outcome {outcome.metric!r}")
        else:
            success_fee = outcome.success_fee if observed >= outcome.target else Decimal("0")
            value_share = max(Decimal("0"), observed - outcome.baseline) * outcome.value_share_rate
            if outcome.maximum_variable_fee is not None:
                success_fee = min(success_fee, outcome.maximum_variable_fee)
                value_share = min(
                    value_share,
                    outcome.maximum_variable_fee - success_fee,
                )
            components["outcome_success_fee"] = success_fee
            components["outcome_value_share"] = value_share
            explanation.append(
                f"observed {outcome.metric}={observed}; target={outcome.target}"
            )
        conditions.append(
            f"outcome fee uses {outcome.metric} with {outcome.value_share_rate} value share"
        )

    subtotal = sum(components.values(), Decimal("0"))
    if plan.rights_adjustment_rate:
        adjustment = subtotal * plan.rights_adjustment_rate
        components["rights_adjustment"] = adjustment
        explanation.append(f"rights adjustment: +{plan.rights_adjustment_rate:.2%}")
    if plan.privacy_adjustment_rate:
        adjustment = subtotal * plan.privacy_adjustment_rate
        components["privacy_adjustment"] = adjustment
        explanation.append(
            f"{plan.privacy_level.value} delivery adjustment: +{plan.privacy_adjustment_rate:.2%}"
        )
    subtotal = sum(components.values(), Decimal("0"))
    if plan.quality_guarantee is not None:
        premium = subtotal * plan.quality_guarantee.premium_rate
        components["quality_guarantee_premium"] = premium
        conditions.append(
            f"{plan.quality_guarantee.metric} >= {plan.quality_guarantee.minimum}; "
            "shortfall credit applies"
        )
    subtotal = sum(components.values(), Decimal("0"))
    if plan.freshness is not None:
        eligible = (
            scenario.age_seconds is not None
            and scenario.age_seconds <= plan.freshness.maximum_age_seconds
        )
        premium = subtotal * plan.freshness.premium_rate if eligible else Decimal("0")
        components["freshness_premium"] = premium
        conditions.append(
            f"delivered age <= {plan.freshness.maximum_age_seconds} seconds; breach credit applies"
        )
        if scenario.age_seconds is None:
            explanation.append("freshness premium pending an age measurement")
        elif eligible:
            explanation.append(
                f"freshness premium applied at age {scenario.age_seconds} seconds"
            )
        else:
            explanation.append("freshness premium not applied because the age SLA was missed")
    explanation.append(
        f"privacy={plan.privacy_level.value}; rights={_rights_summary(plan.rights)}"
    )
    return components, explanation, conditions


def _rights_cover(offered: RightsBundle, requested: RightsBundle) -> bool:
    if not set(requested.purposes).issubset(set(offered.purposes)):
        return False
    if requested.commercial_use is True and offered.commercial_use is not True:
        return False
    if requested.redistribution is True and offered.redistribution is not True:
        return False
    if requested.exclusivity not in {None, "none", "non_exclusive"}:
        if offered.exclusivity != requested.exclusivity:
            return False
    if not set(requested.jurisdictions).issubset(set(offered.jurisdictions)):
        return False
    if requested.valid_until is not None and offered.valid_until is not None:
        if requested.valid_until > offered.valid_until:
            return False
    return True


def _rights_summary(rights: RightsBundle) -> str:
    permissions = [*rights.purposes]
    if rights.commercial_use:
        permissions.append("commercial")
    if rights.redistribution:
        permissions.append("redistribution")
    if rights.exclusivity:
        permissions.append(rights.exclusivity)
    return ",".join(permissions) if permissions else "unspecified"


__all__ = [
    "BillingPeriod",
    "ChargingModel",
    "CommercialOffer",
    "CommercialOfferSet",
    "CommercialPlan",
    "CommercialPricingModel",
    "CommercialPricingProduct",
    "CommercialSettlement",
    "FreshnessTerm",
    "OutcomeTerm",
    "PricingFailure",
    "PricingScenario",
    "PrivacyLevel",
    "QualityGuarantee",
    "UsageTier",
]
