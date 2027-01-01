"""Market-mechanism families with one auditable evaluation contract."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from itertools import combinations
from time import perf_counter
from typing import Any, Mapping

from datavalor.core import ComponentSpec, RunContext

from .interfaces import PricingMechanism
from .mechanisms import (
    McAfeeDoubleAuction,
    PostedPriceMechanism,
    SecondPriceAuction,
    _outcome,
)
from .mechanisms_advanced import BudgetAwareProcurement
from .models import Allocation, Ask, Money, Payment, PricingOutcome, PricingRequest
from .properties import check_budget_feasibility, check_individual_rationality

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


def _currencies(request: PricingRequest) -> set[str]:
    return {
        *(bid.amount.currency for bid in request.bids),
        *(ask.reserve.currency for ask in request.asks),
    }


def _require_single_currency(request: PricingRequest) -> str:
    currencies = _currencies(request)
    if len(currencies) > 1:
        raise ValueError("mechanism reports must use one currency per run")
    return next(iter(currencies), str(request.market_context.get("currency", "CNY")))


class MechanismFamily(str, Enum):
    POSTED_PRICE = "posted_price"
    SINGLE_SIDED_AUCTION = "single_sided_auction"
    DOUBLE_MARKET = "double_market"
    BUDGET_PROCUREMENT = "budget_procurement"
    COMBINATORIAL_PROCUREMENT = "combinatorial_procurement"
    MULTI_ATTRIBUTE_MATCHING = "multi_attribute_matching"
    BARGAINING = "bargaining"
    REVENUE_SHARING = "revenue_sharing"
    DYNAMIC = "dynamic"


@dataclass(frozen=True)
class MechanismConfiguration:
    mechanism_id: str
    component: str
    family: MechanismFamily
    parameters: Mapping[str, Any] = field(default_factory=dict)
    runtime_parameters: Mapping[str, Any] = field(default_factory=dict)
    assumptions: tuple[str, ...] = ()
    complexity: str = "unspecified"


@dataclass(frozen=True)
class WelfareSummary:
    reported_welfare: Decimal | None
    buyer_value: Decimal
    seller_cost: Decimal
    social_welfare: Decimal
    source: str


@dataclass(frozen=True)
class RevenueSummary:
    buyer_payments_by_currency: Mapping[str, Decimal]
    seller_revenue_by_currency: Mapping[str, Decimal]
    platform_net_revenue_by_currency: Mapping[str, Decimal]


@dataclass(frozen=True)
class FairnessSummary:
    participant_coverage: float
    buyer_allocation_jain: float | None
    seller_revenue_jain: float | None
    seller_revenue_gini: float | None
    individual_rationality: bool | None
    budget_feasible: bool | None
    diagnostics: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ComputationalCost:
    complexity: str
    elapsed_seconds: float
    work_units: int
    bid_count: int
    ask_count: int
    product_count: int


@dataclass(frozen=True)
class MechanismRunReport:
    configuration: MechanismConfiguration
    outcome: PricingOutcome
    payments: tuple[Payment, ...]
    welfare: WelfareSummary
    revenue: RevenueSummary
    fairness: FairnessSummary
    computational_cost: ComputationalCost


class CombinatorialProcurementMechanism(PricingMechanism):
    """Select value-maximizing non-overlapping asks under a buyer budget.

    Ask reserves are interpreted as unit costs and ``ask_values`` in the market
    context supplies the buyer's public value for each ask. Exact enumeration
    is used for small markets and a deterministic value-per-cost heuristic for
    larger ones.
    """

    def __init__(self, max_exact_asks: int = 20) -> None:
        if max_exact_asks < 1:
            raise ValueError("max_exact_asks must be positive")
        self.max_exact_asks = max_exact_asks

    @property
    def spec(self) -> ComponentSpec:
        return ComponentSpec(
            "combinatorial_procurement",
            "1.0.0",
            "data_price",
            "pricing_mechanism",
            capabilities=("budget", "bundle", "winner_determination"),
            modalities=("offers",),
            task_types=("procurement",),
            complexity="exponential",
            privacy_requirements=("asks", "buyer_values"),
            scale_limit=("exact_asks", self.max_exact_asks),
        )

    def price(self, request: PricingRequest, context: RunContext) -> PricingOutcome:
        del context
        currency = _require_single_currency(request)
        budget = _decimal(
            request.market_context.get("budget", 0), name="budget", minimum=Decimal("0")
        )
        buyer = str(request.market_context.get("buyer_id", "buyer"))
        raw_values = request.market_context.get("ask_values", {})
        allow_overlap = bool(request.market_context.get("allow_product_overlap", False))
        entries = []
        for ask in request.asks:
            cost = ask.reserve.amount * max(Decimal("0"), ask.quantity)
            value = _decimal(
                raw_values.get(ask.ask_id, raw_values.get(ask.seller_id, 0)),
                name=f"ask_values[{ask.ask_id}]",
                minimum=Decimal("0"),
            )
            if ask.quantity > 0 and cost >= 0 and value >= 0:
                entries.append((ask, cost, value))
        operations = 0
        if len(entries) <= self.max_exact_asks:
            selected: tuple[tuple[Ask, Decimal, Decimal], ...] = ()
            best_value = Decimal("-1")
            best_cost = Decimal("0")
            best_ids: tuple[str, ...] = ()
            for size in range(len(entries) + 1):
                for candidate in combinations(entries, size):
                    operations += 1
                    cost = sum((item[1] for item in candidate), Decimal("0"))
                    if cost > budget or (not allow_overlap and _has_product_overlap(candidate)):
                        continue
                    value = sum((item[2] for item in candidate), Decimal("0"))
                    identifiers = tuple(sorted(item[0].ask_id for item in candidate))
                    better = value > best_value
                    better = better or (
                        value == best_value
                        and (cost < best_cost or (cost == best_cost and identifiers < best_ids))
                    )
                    if better:
                        best_value, best_cost, best_ids = value, cost, identifiers
                        selected = candidate
            selection_mode = "exact"
        else:
            selected_items = []
            spent = Decimal("0")
            covered: set[str] = set()
            ordered = sorted(
                entries,
                key=lambda item: (
                    -(item[2] / max(item[1], Decimal("1e-12"))),
                    item[0].ask_id,
                ),
            )
            for item in ordered:
                operations += 1
                ask, cost, _ = item
                conflict = not allow_overlap and bool(covered.intersection(ask.product_ids))
                if not conflict and spent + cost <= budget:
                    selected_items.append(item)
                    spent += cost
                    covered.update(ask.product_ids)
            selected = tuple(selected_items)
            selection_mode = "greedy"
        allocations = []
        payments = []
        for ask, cost, value in sorted(selected, key=lambda item: item[0].ask_id):
            allocations.append(
                Allocation(
                    buyer,
                    ask.product_ids,
                    ask.quantity,
                    Money(value, currency),
                    {"seller_id": ask.seller_id, "ask_id": ask.ask_id},
                )
            )
            payments.append(
                Payment(
                    buyer,
                    ask.seller_id,
                    Money(cost, currency),
                    "combinatorial_procurement",
                    ask.product_ids,
                    {"ask_id": ask.ask_id},
                )
            )
        spent = sum((item[1] for item in selected), Decimal("0"))
        total_value = sum((item[2] for item in selected), Decimal("0"))
        return _outcome(
            self.spec.name,
            allocations,
            payments,
            welfare=total_value - spent,
            diagnostics={
                "budget": str(budget),
                "spent": str(spent),
                "selected_value": str(total_value),
                "selection_mode": selection_mode,
                "winner_ask_ids": tuple(item[0].ask_id for item in selected),
                "operation_count": operations,
            },
        )


def _has_product_overlap(candidate: tuple[tuple[Ask, Decimal, Decimal], ...]) -> bool:
    seen: set[str] = set()
    for ask, _, _ in candidate:
        products = set(ask.product_ids)
        if seen.intersection(products):
            return True
        seen.update(products)
    return False


class MultiAttributeMatchingMechanism(PricingMechanism):
    """Filter hard requirements, score feasible pairs, and clear midpoint trades."""

    DEFAULT_WEIGHTS = {
        "price": Decimal("0.40"),
        "quality": Decimal("0.25"),
        "freshness": Decimal("0.15"),
        "reputation": Decimal("0.10"),
        "rights_fit": Decimal("0.10"),
    }

    @property
    def spec(self) -> ComponentSpec:
        return ComponentSpec(
            "multi_attribute_matching",
            "1.0.0",
            "data_price",
            "pricing_mechanism",
            capabilities=("matching", "multi_attribute", "hard_constraints"),
        )

    def price(self, request: PricingRequest, context: RunContext) -> PricingOutcome:
        del context
        _require_single_currency(request)
        raw_weights = request.market_context.get("attribute_weights", {})
        weights = {
            **self.DEFAULT_WEIGHTS,
            **{
                str(name): _decimal(value, name=f"attribute_weights[{name}]", minimum=Decimal("0"))
                for name, value in raw_weights.items()
            },
        }
        products = {product.product_id: product for product in request.products}
        candidates = []
        operations = 0
        for bid in request.bids:
            for ask in request.asks:
                if bid.amount.currency != ask.reserve.currency or bid.amount.amount < ask.reserve.amount:
                    continue
                for product_id in sorted(set(bid.product_ids).intersection(ask.product_ids)):
                    operations += 1
                    product = products.get(product_id)
                    if product is None:
                        continue
                    attributes = {**product.metadata, **ask.metadata}
                    components = {
                        "price": _unit(
                            (bid.amount.amount - ask.reserve.amount)
                            / max(bid.amount.amount, Decimal("1e-12"))
                        ),
                        "quality": _unit(attributes.get("quality", 0)),
                        "freshness": _unit(attributes.get("freshness", 0)),
                        "reputation": _unit(attributes.get("reputation", 0)),
                        "rights_fit": _unit(attributes.get("rights_fit", 1)),
                    }
                    requirements = {
                        "quality": _decimal(
                            bid.constraints.get("min_quality", 0), name="min_quality"
                        ),
                        "freshness": _decimal(
                            bid.constraints.get("min_freshness", 0), name="min_freshness"
                        ),
                        "reputation": _decimal(
                            bid.constraints.get("min_reputation", 0), name="min_reputation"
                        ),
                        "rights_fit": _decimal(
                            bid.constraints.get("min_rights_fit", 0), name="min_rights_fit"
                        ),
                    }
                    if any(components[name] < threshold for name, threshold in requirements.items()):
                        continue
                    denominator = sum((weights[name] for name in components), Decimal("0"))
                    score = (
                        sum(
                            (components[name] * weights[name] for name in components),
                            Decimal("0"),
                        )
                        / denominator
                        if denominator
                        else Decimal("0")
                    )
                    candidates.append((score, bid, ask, product_id, components))
        candidates.sort(key=lambda item: (-item[0], item[1].bid_id, item[2].ask_id, item[3]))
        matched_bids: set[str] = set()
        matched_asks: set[str] = set()
        allocations = []
        payments = []
        welfare = Decimal("0")
        for score, bid, ask, product_id, components in candidates:
            if bid.bid_id in matched_bids or ask.ask_id in matched_asks:
                continue
            quantity = min(bid.quantity, ask.quantity)
            if quantity <= 0:
                continue
            unit_price = (bid.amount.amount + ask.reserve.amount) / 2
            allocations.append(
                Allocation(
                    bid.buyer_id,
                    (product_id,),
                    quantity,
                    Money(bid.amount.amount * quantity, bid.amount.currency),
                    {
                        "seller_id": ask.seller_id,
                        "match_score": str(score),
                        "score_components": {name: str(value) for name, value in components.items()},
                    },
                )
            )
            payments.append(
                Payment(
                    bid.buyer_id,
                    ask.seller_id,
                    Money(unit_price * quantity, bid.amount.currency),
                    "multi_attribute_midpoint",
                    (product_id,),
                    {"match_score": str(score), "unit_price": str(unit_price)},
                )
            )
            welfare += (bid.amount.amount - ask.reserve.amount) * quantity
            matched_bids.add(bid.bid_id)
            matched_asks.add(ask.ask_id)
        return _outcome(
            self.spec.name,
            allocations,
            payments,
            welfare=welfare,
            diagnostics={
                "candidate_count": len(candidates),
                "match_count": len(allocations),
                "weights": weights,
                "operation_count": operations,
            },
        )


def _unit(value: Any) -> Decimal:
    return min(Decimal("1"), max(Decimal("0"), _decimal(value, name="attribute")))


class AlternatingOffersBargainingMechanism(PricingMechanism):
    """Finite-round bilateral bargaining with explicit concession schedules."""

    def __init__(
        self,
        maximum_rounds: int = 10,
        buyer_concession_rate: Decimal | float = Decimal("0.10"),
        seller_concession_rate: Decimal | float = Decimal("0.10"),
    ) -> None:
        if maximum_rounds < 1:
            raise ValueError("maximum_rounds must be positive")
        self.maximum_rounds = maximum_rounds
        self.buyer_concession_rate = _decimal(
            buyer_concession_rate,
            name="buyer_concession_rate",
            minimum=Decimal("0"),
        )
        self.seller_concession_rate = _decimal(
            seller_concession_rate,
            name="seller_concession_rate",
            minimum=Decimal("0"),
        )

    @property
    def spec(self) -> ComponentSpec:
        return ComponentSpec(
            "alternating_offers_bargaining",
            "1.0.0",
            "data_price",
            "pricing_mechanism",
            capabilities=("bargaining", "bilateral", "offer_trace"),
        )

    def price(self, request: PricingRequest, context: RunContext) -> PricingOutcome:
        del context
        _require_single_currency(request)
        pairs = []
        for bid in request.bids:
            for ask in request.asks:
                if bid.amount.currency != ask.reserve.currency:
                    continue
                products = tuple(sorted(set(bid.product_ids).intersection(ask.product_ids)))
                if products and bid.amount.amount >= ask.reserve.amount:
                    pairs.append((bid.amount.amount - ask.reserve.amount, bid, ask, products))
        if not pairs:
            return _outcome(
                self.spec.name,
                diagnostics={"agreement": False, "rounds": 0, "offer_trace": ()},
            )
        surplus, bid, ask, products = max(
            pairs, key=lambda item: (item[0], item[1].bid_id, item[2].ask_id)
        )
        trace = []
        agreement = None
        for round_number in range(1, self.maximum_rounds + 1):
            buyer_offer = min(
                bid.amount.amount,
                ask.reserve.amount + surplus * self.buyer_concession_rate * round_number,
            )
            seller_offer = max(
                ask.reserve.amount,
                bid.amount.amount - surplus * self.seller_concession_rate * round_number,
            )
            trace.append(
                {
                    "round": round_number,
                    "buyer_offer": str(buyer_offer),
                    "seller_offer": str(seller_offer),
                }
            )
            if buyer_offer >= seller_offer:
                agreement = (buyer_offer + seller_offer) / 2
                break
        if agreement is None:
            return _outcome(
                self.spec.name,
                diagnostics={
                    "agreement": False,
                    "rounds": self.maximum_rounds,
                    "offer_trace": tuple(trace),
                    "operation_count": len(trace),
                },
            )
        quantity = min(bid.quantity, ask.quantity)
        return _outcome(
            self.spec.name,
            (
                Allocation(
                    bid.buyer_id,
                    products,
                    quantity,
                    Money(bid.amount.amount * quantity, bid.amount.currency),
                    {"seller_id": ask.seller_id},
                ),
            ),
            (
                Payment(
                    bid.buyer_id,
                    ask.seller_id,
                    Money(agreement * quantity, bid.amount.currency),
                    "bargained_price",
                    products,
                    {"round": len(trace)},
                ),
            ),
            welfare=surplus * quantity,
            diagnostics={
                "agreement": True,
                "rounds": len(trace),
                "agreement_unit_price": str(agreement),
                "offer_trace": tuple(trace),
                "operation_count": len(trace),
            },
        )


class ContributionRevenueSharingMechanism(PricingMechanism):
    """Reconcile realized revenue across suppliers using declared contributions."""

    @property
    def spec(self) -> ComponentSpec:
        return ComponentSpec(
            "contribution_revenue_sharing",
            "1.0.0",
            "data_price",
            "pricing_mechanism",
            capabilities=("revenue_sharing", "contribution", "reconciliation"),
        )

    def price(self, request: PricingRequest, context: RunContext) -> PricingOutcome:
        del context
        currency = _require_single_currency(request)
        total = _decimal(
            request.market_context.get("total_revenue", 0),
            name="total_revenue",
            minimum=Decimal("0"),
        )
        raw = request.market_context.get("contributions", {})
        actors = tuple(sorted({ask.seller_id for ask in request.asks} | set(map(str, raw))))
        if total and not actors:
            raise ValueError("non-zero revenue requires at least one recipient")
        weights = {
            actor: max(
                Decimal("0"),
                _decimal(raw.get(actor, 0), name=f"contributions[{actor}]"),
            )
            for actor in actors
        }
        denominator = sum(weights.values(), Decimal("0"))
        if actors and denominator == 0:
            weights = {actor: Decimal("1") for actor in actors}
            denominator = Decimal(len(actors))
        payments = []
        allocated = Decimal("0")
        for index, actor in enumerate(actors):
            amount = (
                total - allocated
                if index == len(actors) - 1
                else (total * weights[actor] / denominator).quantize(
                    _CENT, rounding=ROUND_HALF_UP
                )
            )
            allocated += amount
            payments.append(
                Payment(
                    str(request.market_context.get("revenue_source", "platform")),
                    actor,
                    Money(amount, currency),
                    "contribution_revenue_share",
                    (),
                    {"weight": str(weights[actor])},
                )
            )
        return _outcome(
            self.spec.name,
            (),
            payments,
            welfare=total,
            diagnostics={
                "total_revenue": str(total),
                "reconciled": allocated == total,
                "recipient_count": len(actors),
                "operation_count": len(actors),
            },
        )


class DynamicPostedPriceMechanism(PricingMechanism):
    """Posted price that updates multiplicatively from observed acceptance."""

    def __init__(
        self,
        initial_price: Decimal | float = Decimal("50"),
        learning_rate: Decimal | float = Decimal("0.10"),
        target_acceptance: Decimal | float = Decimal("0.50"),
        currency: str = "CNY",
        minimum_price: Decimal | float = Decimal("0"),
        maximum_price: Decimal | float | None = None,
    ) -> None:
        self.price_value = _decimal(initial_price, name="initial_price", minimum=Decimal("0"))
        self.learning_rate = _decimal(
            learning_rate, name="learning_rate", minimum=Decimal("0")
        )
        self.target_acceptance = _decimal(
            target_acceptance, name="target_acceptance", minimum=Decimal("0")
        )
        if self.target_acceptance > 1:
            raise ValueError("target_acceptance must not exceed 1")
        self.minimum_price = _decimal(
            minimum_price, name="minimum_price", minimum=Decimal("0")
        )
        self.maximum_price = (
            None
            if maximum_price is None
            else _decimal(maximum_price, name="maximum_price", minimum=self.minimum_price)
        )
        self.currency = currency
        self.round = 0

    @property
    def spec(self) -> ComponentSpec:
        return ComponentSpec(
            "dynamic_posted_price",
            "1.0.0",
            "data_price",
            "pricing_mechanism",
            capabilities=("posted_price", "dynamic", "acceptance_feedback"),
        )

    def price(self, request: PricingRequest, context: RunContext) -> PricingOutcome:
        del context
        if _currencies(request) and _currencies(request) != {self.currency}:
            raise ValueError("dynamic posted price currency mismatch")
        self.round += 1
        current = self.price_value.quantize(_CENT, rounding=ROUND_HALF_UP)
        eligible = [bid for bid in request.bids if bid.amount.amount >= current]
        winner = max(eligible, key=lambda item: (item.amount.amount, item.bid_id), default=None)
        ask = None
        if winner is not None and request.asks:
            feasible = [
                item
                for item in request.asks
                if set(item.product_ids).intersection(winner.product_ids)
                and item.reserve.amount <= current
            ]
            ask = min(feasible, key=lambda item: (item.reserve.amount, item.ask_id), default=None)
            if ask is None:
                winner = None
        accepted = winner is not None
        signal = Decimal("1") if accepted else Decimal("0")
        next_price = self.price_value * (
            Decimal("1") + self.learning_rate * (signal - self.target_acceptance)
        )
        next_price = max(self.minimum_price, next_price)
        if self.maximum_price is not None:
            next_price = min(self.maximum_price, next_price)
        self.price_value = next_price
        diagnostics = {
            "round": self.round,
            "posted_price": str(current),
            "accepted": accepted,
            "next_price": str(next_price),
            "target_acceptance": str(self.target_acceptance),
            "operation_count": len(request.bids) + len(request.asks),
        }
        if winner is None:
            return _outcome(self.spec.name, diagnostics=diagnostics)
        products = (
            tuple(sorted(set(winner.product_ids).intersection(ask.product_ids)))
            if ask is not None
            else winner.product_ids
        )
        quantity = min(winner.quantity, ask.quantity) if ask is not None else winner.quantity
        seller = ask.seller_id if ask is not None else "platform"
        seller_cost = ask.reserve.amount if ask is not None else Decimal("0")
        return _outcome(
            self.spec.name,
            (
                Allocation(
                    winner.buyer_id,
                    products,
                    quantity,
                    Money(winner.amount.amount * quantity, self.currency),
                    {"seller_id": seller},
                ),
            ),
            (
                Payment(
                    winner.buyer_id,
                    seller,
                    Money(current * quantity, self.currency),
                    "dynamic_posted_price",
                    products,
                ),
            ),
            welfare=(winner.amount.amount - seller_cost) * quantity,
            diagnostics=diagnostics,
        )


@dataclass
class _SuiteEntry:
    mechanism: PricingMechanism
    configuration: MechanismConfiguration


class MarketMechanismSuite:
    """Registry-like runner that makes heterogeneous mechanism results comparable."""

    def __init__(self) -> None:
        self._entries: dict[str, _SuiteEntry] = {}

    def register(
        self,
        mechanism_id: str,
        mechanism: PricingMechanism,
        family: MechanismFamily,
        *,
        parameters: Mapping[str, Any] | None = None,
        assumptions: tuple[str, ...] = (),
        complexity: str = "unspecified",
    ) -> None:
        if not mechanism_id.strip():
            raise ValueError("mechanism_id must not be empty")
        if mechanism_id in self._entries:
            raise ValueError(f"mechanism_id already registered: {mechanism_id}")
        if not isinstance(family, MechanismFamily):
            family = MechanismFamily(str(family))
        configuration = MechanismConfiguration(
            mechanism_id,
            mechanism.spec.name,
            family,
            dict(parameters or {}),
            {},
            tuple(assumptions),
            complexity,
        )
        self._entries[mechanism_id] = _SuiteEntry(mechanism, configuration)

    def names(self) -> tuple[str, ...]:
        return tuple(self._entries)

    def families(self) -> tuple[MechanismFamily, ...]:
        return tuple(entry.configuration.family for entry in self._entries.values())

    def configuration(self, mechanism_id: str) -> MechanismConfiguration:
        return self._entry(mechanism_id).configuration

    def run(
        self,
        mechanism_id: str,
        request: PricingRequest,
        context: RunContext,
    ) -> MechanismRunReport:
        entry = self._entry(mechanism_id)
        started = perf_counter()
        outcome = entry.mechanism.price(request, context)
        elapsed = perf_counter() - started
        payments = tuple(outcome.payments)
        welfare = _welfare_summary(outcome, request)
        revenue = _revenue_summary(payments, request)
        fairness = _fairness_summary(outcome, request, revenue)
        reported_operations = outcome.diagnostics.get("operation_count")
        work_units = (
            int(reported_operations)
            if reported_operations is not None
            else len(request.bids)
            + len(request.asks)
            + len(request.products)
            + len(outcome.allocations)
            + len(payments)
        )
        cost = ComputationalCost(
            entry.configuration.complexity,
            elapsed,
            max(0, work_units),
            len(request.bids),
            len(request.asks),
            len(request.products),
        )
        configuration = MechanismConfiguration(
            entry.configuration.mechanism_id,
            entry.configuration.component,
            entry.configuration.family,
            entry.configuration.parameters,
            dict(request.market_context),
            entry.configuration.assumptions,
            entry.configuration.complexity,
        )
        return MechanismRunReport(
            configuration,
            outcome,
            payments,
            welfare,
            revenue,
            fairness,
            cost,
        )

    def _entry(self, mechanism_id: str) -> _SuiteEntry:
        try:
            return self._entries[mechanism_id]
        except KeyError as exc:
            raise KeyError(f"unknown market mechanism: {mechanism_id}") from exc


def default_market_mechanism_suite() -> MarketMechanismSuite:
    """Build one representative executable mechanism for each supported family."""
    suite = MarketMechanismSuite()
    suite.register(
        "posted_price",
        PostedPriceMechanism(50),
        MechanismFamily.POSTED_PRICE,
        parameters={"price": Decimal("50"), "currency": "CNY"},
        assumptions=("seller posts a take-it-or-leave-it price",),
        complexity="O(b log b)",
    )
    suite.register(
        "single_sided_auction",
        SecondPriceAuction(),
        MechanismFamily.SINGLE_SIDED_AUCTION,
        assumptions=("one seller and one indivisible allocation", "truthful sealed bids"),
        complexity="O(b log b)",
    )
    suite.register(
        "double_market",
        McAfeeDoubleAuction(),
        MechanismFamily.DOUBLE_MARKET,
        assumptions=("homogeneous single-unit reports",),
        complexity="O((b+s) log(b+s))",
    )
    suite.register(
        "budget_procurement",
        BudgetAwareProcurement(),
        MechanismFamily.BUDGET_PROCUREMENT,
        assumptions=("divisible quantity", "declared buyer budget"),
        complexity="O(s log s)",
    )
    suite.register(
        "combinatorial_procurement",
        CombinatorialProcurementMechanism(),
        MechanismFamily.COMBINATORIAL_PROCUREMENT,
        parameters={"max_exact_asks": 20},
        assumptions=("public ask values", "non-overlapping products unless enabled"),
        complexity="O(2^s) exact; O(s log s) fallback",
    )
    suite.register(
        "multi_attribute_matching",
        MultiAttributeMatchingMechanism(),
        MechanismFamily.MULTI_ATTRIBUTE_MATCHING,
        parameters={"weights": MultiAttributeMatchingMechanism.DEFAULT_WEIGHTS},
        assumptions=("normalized attributes", "midpoint settlement"),
        complexity="O(b*s*p + m log m)",
    )
    suite.register(
        "bargaining",
        AlternatingOffersBargainingMechanism(),
        MechanismFamily.BARGAINING,
        parameters={
            "maximum_rounds": 10,
            "buyer_concession_rate": Decimal("0.10"),
            "seller_concession_rate": Decimal("0.10"),
        },
        assumptions=("observable reservation reports", "fixed concession schedule"),
        complexity="O(b*s + r)",
    )
    suite.register(
        "revenue_sharing",
        ContributionRevenueSharingMechanism(),
        MechanismFamily.REVENUE_SHARING,
        assumptions=("non-negative declared contributions",),
        complexity="O(s log s)",
    )
    suite.register(
        "dynamic_pricing",
        DynamicPostedPriceMechanism(),
        MechanismFamily.DYNAMIC,
        parameters={
            "initial_price": Decimal("50"),
            "learning_rate": Decimal("0.10"),
            "target_acceptance": Decimal("0.50"),
        },
        assumptions=("sequential rounds", "acceptance feedback"),
        complexity="O(b+s) per round",
    )
    return suite


def _welfare_summary(outcome: PricingOutcome, request: PricingRequest) -> WelfareSummary:
    bid_by_buyer = {bid.buyer_id: bid for bid in request.bids}
    asks_by_seller = {ask.seller_id: ask for ask in request.asks}
    buyer_value = Decimal("0")
    seller_cost = Decimal("0")
    for allocation in outcome.allocations:
        if allocation.reported_value is not None:
            buyer_value += allocation.reported_value.amount
        elif allocation.buyer_id in bid_by_buyer:
            buyer_value += bid_by_buyer[allocation.buyer_id].amount.amount * allocation.quantity
        seller_id = str(allocation.metadata.get("seller_id", ""))
        if seller_id in asks_by_seller:
            seller_cost += asks_by_seller[seller_id].reserve.amount * allocation.quantity
    estimated = buyer_value - seller_cost
    if outcome.welfare is not None:
        social = outcome.welfare
        source = "mechanism"
    else:
        social = estimated
        source = "allocation_estimate"
    return WelfareSummary(outcome.welfare, buyer_value, seller_cost, social, source)


def _revenue_summary(
    payments: tuple[Payment, ...], request: PricingRequest
) -> RevenueSummary:
    buyers = {bid.buyer_id for bid in request.bids}
    if "buyer_id" in request.market_context:
        buyers.add(str(request.market_context["buyer_id"]))
    sellers = {ask.seller_id for ask in request.asks}
    buyer_payments: dict[str, Decimal] = {}
    seller_revenue: dict[str, Decimal] = {}
    platform_net: dict[str, Decimal] = {}
    for payment in payments:
        currency = payment.amount.currency
        if payment.payer_id in buyers:
            buyer_payments[currency] = buyer_payments.get(currency, Decimal("0")) + payment.amount.amount
        if payment.payee_id in sellers or payment.payee_id != "platform":
            if payment.payee_id not in buyers:
                seller_revenue[currency] = seller_revenue.get(currency, Decimal("0")) + payment.amount.amount
        if payment.payee_id == "platform":
            platform_net[currency] = platform_net.get(currency, Decimal("0")) + payment.amount.amount
        if payment.payer_id == "platform":
            platform_net[currency] = platform_net.get(currency, Decimal("0")) - payment.amount.amount
    return RevenueSummary(buyer_payments, seller_revenue, platform_net)


def _fairness_summary(
    outcome: PricingOutcome,
    request: PricingRequest,
    revenue: RevenueSummary,
) -> FairnessSummary:
    buyers = tuple(sorted({bid.buyer_id for bid in request.bids}))
    sellers = tuple(sorted({ask.seller_id for ask in request.asks}))
    buyer_quantities = {actor: Decimal("0") for actor in buyers}
    seller_amounts = {actor: Decimal("0") for actor in sellers}
    for allocation in outcome.allocations:
        buyer_quantities[allocation.buyer_id] = (
            buyer_quantities.get(allocation.buyer_id, Decimal("0")) + allocation.quantity
        )
    for payment in outcome.payments:
        if payment.payee_id != "platform" and payment.payee_id not in buyer_quantities:
            seller_amounts[payment.payee_id] = (
                seller_amounts.get(payment.payee_id, Decimal("0")) + payment.amount.amount
            )
    participants = set(buyers) | set(sellers)
    if "buyer_id" in request.market_context:
        participants.add(str(request.market_context["buyer_id"]))
    winners = {
        *(allocation.buyer_id for allocation in outcome.allocations),
        *(payment.payee_id for payment in outcome.payments if payment.payee_id != "platform"),
    }
    coverage = len(winners.intersection(participants)) / len(participants) if participants else 0.0
    ir = check_individual_rationality(outcome, request)["holds"] if request.bids else None
    raw_budgets = request.market_context.get("budgets")
    if raw_budgets is None and "budget" in request.market_context:
        raw_budgets = {
            str(request.market_context.get("buyer_id", "buyer")): request.market_context["budget"]
        }
    budget_holds = None
    if raw_budgets is not None:
        budgets = {str(actor): Decimal(str(value)) for actor, value in raw_budgets.items()}
        budget_holds = check_budget_feasibility(outcome, budgets)["holds"]
    seller_values = tuple(seller_amounts.values())
    return FairnessSummary(
        coverage,
        _jain(tuple(buyer_quantities.values())),
        _jain(seller_values),
        _gini(seller_values),
        ir,
        budget_holds,
        {
            "buyer_count": len(buyers),
            "seller_count": len(sellers),
            "winner_count": len(winners),
            "seller_revenue_by_currency": revenue.seller_revenue_by_currency,
        },
    )


def _jain(values: tuple[Decimal, ...]) -> float | None:
    if not values or sum(values, Decimal("0")) == 0:
        return None
    numerator = sum(values, Decimal("0")) ** 2
    denominator = Decimal(len(values)) * sum((value * value for value in values), Decimal("0"))
    return float(numerator / denominator) if denominator else None


def _gini(values: tuple[Decimal, ...]) -> float | None:
    if not values or sum(values, Decimal("0")) == 0:
        return None
    ordered = sorted(values)
    size = Decimal(len(ordered))
    weighted = sum(
        (Decimal(index) * value for index, value in enumerate(ordered, start=1)),
        Decimal("0"),
    )
    return float((Decimal("2") * weighted) / (size * sum(ordered)) - (size + 1) / size)


__all__ = [
    "AlternatingOffersBargainingMechanism",
    "CombinatorialProcurementMechanism",
    "ComputationalCost",
    "ContributionRevenueSharingMechanism",
    "DynamicPostedPriceMechanism",
    "FairnessSummary",
    "MarketMechanismSuite",
    "MechanismConfiguration",
    "MechanismFamily",
    "MechanismRunReport",
    "MultiAttributeMatchingMechanism",
    "RevenueSummary",
    "WelfareSummary",
    "default_market_mechanism_suite",
]
