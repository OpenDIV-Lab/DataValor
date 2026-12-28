"""Finite-domain transcript privacy and adversarial constraint audits.

The audit is empirical: it evaluates the declared report grid under a fixed
seed.  It neither establishes differential privacy nor proves incentive or
coalition properties outside that finite domain.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal
from statistics import fmean
from typing import Any, Iterable

from .market_contract import (
    procurement_payment_complete,
    trading_payment_complete,
    validate_market_structure,
)
from .models import MarketOutcome, MethodSpec, ProcurementCase, TradeCase
from .stress import bid_reports, cost_reports


@dataclass(frozen=True)
class AuditValue:
    value: float | int | None = None
    reason: str | None = None

    @classmethod
    def na(cls, reason: str) -> "AuditValue":
        return cls(value=None, reason=reason)


@dataclass(frozen=True)
class FiniteReportAudit:
    attack_count: int
    mean_leakage_bits: AuditValue
    max_leakage_ratio: AuditValue
    constraint_failure_rate: AuditValue
    budget_failure_rate: AuditValue
    ir_failure_rate: AuditValue
    false_trade_failure_rate: AuditValue
    worst_deficit_ratio: AuditValue
    max_deviation_gain: AuditValue
    profitable_deviation_count: AuditValue


def _decimal_text(value: Decimal) -> str:
    normalized = value.normalize()
    return "0" if normalized == 0 else format(normalized, "f")


def public_transcript_signature(outcome: MarketOutcome) -> tuple[Any, ...]:
    """Canonicalize public allocation and payment fields, excluding diagnostics."""

    allocations = tuple(
        sorted(
            (
                allocation.actor_id,
                allocation.counterparty_id or "",
                tuple(sorted(allocation.product_ids)),
                _decimal_text(allocation.quantity),
            )
            for allocation in outcome.allocations
        )
    )
    payments = tuple(
        sorted(
            (
                payment.payer_id,
                payment.payee_id,
                _decimal_text(payment.amount),
                payment.reason,
                tuple(sorted(payment.product_ids)),
            )
            for payment in outcome.payments
        )
    )
    return tuple(sorted(outcome.selected_ids)), allocations, payments


def _privacy_measures(
    truthful: MarketOutcome,
    alternatives: Iterable[tuple[str, float, MarketOutcome]],
) -> tuple[AuditValue, AuditValue]:
    observed = public_transcript_signature(truthful)
    by_actor: dict[str, list[tuple[float, tuple[Any, ...]]]] = {}
    for actor, report, outcome in alternatives:
        by_actor.setdefault(actor, []).append((report, public_transcript_signature(outcome)))
    if not by_actor:
        return AuditValue.na("empty_report_grid"), AuditValue.na("empty_report_grid")

    bits: list[float] = []
    ratios: list[float] = []
    for candidates in by_actor.values():
        truthful_candidates = [
            signature for multiplier, signature in candidates if multiplier == 1.0
        ]
        if len(truthful_candidates) != 1 or truthful_candidates[0] != observed:
            reason = "truthful_transcript_mismatch"
            return AuditValue.na(reason), AuditValue.na(reason)
        posterior = sum(signature == observed for _, signature in candidates)
        if posterior <= 0:
            reason = "empty_empirical_posterior"
            return AuditValue.na(reason), AuditValue.na(reason)
        leakage = math.log2(len(candidates) / posterior)
        capacity = math.log2(len(candidates))
        bits.append(leakage)
        ratios.append(leakage / capacity if capacity else 0.0)
    return AuditValue(fmean(bits)), AuditValue(max(ratios))


def _unavailable(reason: str) -> FiniteReportAudit:
    missing = AuditValue.na(reason)
    return FiniteReportAudit(
        attack_count=0,
        mean_leakage_bits=missing,
        max_leakage_ratio=missing,
        constraint_failure_rate=missing,
        budget_failure_rate=missing,
        ir_failure_rate=missing,
        false_trade_failure_rate=missing,
        worst_deficit_ratio=missing,
        max_deviation_gain=missing,
        profitable_deviation_count=missing,
    )


def audit_procurement_reports(
    case: ProcurementCase,
    truthful: MarketOutcome,
    spec: MethodSpec,
    method: Any | None,
    seed: int,
) -> FiniteReportAudit:
    if "strategic_reports" not in spec.capabilities:
        return _unavailable("strategic_reports_unsupported")
    if method is None:
        return _unavailable("missing_method_runner")
    if set(case.public.seller_ids) - set(case.true_costs):
        return _unavailable("missing_true_types")

    validate_market_structure(case.public, truthful)
    if not procurement_payment_complete(truthful, spec.capabilities):
        return _unavailable("missing_payments")

    alternatives = [
        (seller, multiplier, method.allocate(public, seed))
        for (seller, multiplier), public in cost_reports(case).items()
    ]
    for _, _, alternative in alternatives:
        validate_market_structure(case.public, alternative)
        if not procurement_payment_complete(alternative, spec.capabilities):
            return _unavailable("missing_payments_in_report_audit")
    mean_bits, max_ratio = _privacy_measures(truthful, alternatives)

    truthful_receipts = {
        seller: sum(
            (payment.amount for payment in truthful.payments if payment.payee_id == seller),
            Decimal("0"),
        )
        for seller in case.public.seller_ids
    }
    truthful_utility = {
        seller: truthful_receipts[seller]
        - (case.true_costs[seller] if seller in truthful.selected_ids else Decimal("0"))
        for seller in case.public.seller_ids
    }
    gains: list[Decimal] = []
    budget_failures: list[bool] = []
    ir_failures: list[bool] = []
    deficits: list[float] = []
    for seller, _, outcome in alternatives:
        receipts = {
            actor: sum(
                (payment.amount for payment in outcome.payments if payment.payee_id == actor),
                Decimal("0"),
            )
            for actor in case.public.seller_ids
        }
        utility = receipts[seller] - (
            case.true_costs[seller] if seller in outcome.selected_ids else Decimal("0")
        )
        gains.append(max(Decimal("0"), utility - truthful_utility[seller]))
        total = sum((payment.amount for payment in outcome.payments), Decimal("0"))
        budget_failures.append(total > case.public.budget)
        paid = {payment.payee_id for payment in outcome.payments}
        ir_failures.append(
            any(
                selected not in paid or receipts[selected] < case.true_costs[selected]
                for selected in outcome.selected_ids
            )
        )
        deficits.append(
            float(max(Decimal("0"), total - case.public.budget) / case.public.budget)
            if case.public.budget
            else float(total > 0)
        )

    if "payments" in spec.capabilities:
        constraint = [budget or ir for budget, ir in zip(budget_failures, ir_failures, strict=True)]
        constraint_rate = AuditValue(fmean(constraint))
        budget_rate = AuditValue(fmean(budget_failures))
        ir_rate = AuditValue(fmean(ir_failures))
        worst_deficit = AuditValue(max(deficits, default=0.0))
    else:
        reason = "payments_unsupported"
        constraint_rate = AuditValue.na(reason)
        budget_rate = AuditValue.na(reason)
        ir_rate = AuditValue.na(reason)
        worst_deficit = AuditValue.na(reason)

    return FiniteReportAudit(
        attack_count=len(alternatives),
        mean_leakage_bits=mean_bits,
        max_leakage_ratio=max_ratio,
        constraint_failure_rate=constraint_rate,
        budget_failure_rate=budget_rate,
        ir_failure_rate=ir_rate,
        false_trade_failure_rate=AuditValue.na("not_trading_track"),
        worst_deficit_ratio=worst_deficit,
        max_deviation_gain=AuditValue(float(max(gains, default=Decimal("0")))),
        profitable_deviation_count=AuditValue(sum(gain > Decimal("1e-12") for gain in gains)),
    )


def _trade_pairs(outcome: MarketOutcome) -> tuple[tuple[str, str], ...]:
    return tuple(
        (allocation.actor_id, allocation.counterparty_id)
        for allocation in outcome.allocations
        if allocation.counterparty_id is not None
    )


def _trader_utility(case: TradeCase, actor: str, outcome: MarketOutcome) -> Decimal:
    pairs = _trade_pairs(outcome)
    paid = sum(
        (payment.amount for payment in outcome.payments if payment.payer_id == actor),
        Decimal("0"),
    )
    received = sum(
        (payment.amount for payment in outcome.payments if payment.payee_id == actor),
        Decimal("0"),
    )
    if actor in case.true_values:
        allocated = any(buyer == actor for buyer, _ in pairs)
        return (case.true_values[actor] if allocated else Decimal("0")) - paid
    allocated = any(seller == actor for _, seller in pairs)
    return received - (case.true_costs[actor] if allocated else Decimal("0"))


def audit_trading_reports(
    case: TradeCase,
    truthful: MarketOutcome,
    spec: MethodSpec,
    method: Any | None,
    seed: int,
) -> FiniteReportAudit:
    if "strategic_reports" not in spec.capabilities:
        return _unavailable("strategic_reports_unsupported")
    if method is None:
        return _unavailable("missing_method_runner")
    actors = (*case.public.buyer_ids, *case.public.seller_ids)
    if set(case.public.buyer_ids) - set(case.true_values) or set(case.public.seller_ids) - set(
        case.true_costs
    ):
        return _unavailable("missing_true_types")

    validate_market_structure(case.public, truthful)
    if not trading_payment_complete(truthful, spec.capabilities):
        return _unavailable("missing_payments")

    alternatives = [
        (actor, multiplier, method.clear(public, seed))
        for (actor, multiplier), public in bid_reports(case).items()
    ]
    for _, _, alternative in alternatives:
        validate_market_structure(case.public, alternative)
        if not trading_payment_complete(alternative, spec.capabilities):
            return _unavailable("missing_payments_in_report_audit")
    mean_bits, max_ratio = _privacy_measures(truthful, alternatives)
    truthful_utility = {actor: _trader_utility(case, actor, truthful) for actor in actors}
    gains: list[Decimal] = []
    budget_failures: list[bool] = []
    ir_failures: list[bool] = []
    false_trade_failures: list[bool] = []
    deficits: list[float] = []
    for actor, _, outcome in alternatives:
        gains.append(
            max(
                Decimal("0"),
                _trader_utility(case, actor, outcome) - truthful_utility[actor],
            )
        )
        pairs = _trade_pairs(outcome)
        ir_failures.append(any(_trader_utility(case, item, outcome) < 0 for item in actors))
        buyer_payment = sum(
            (
                payment.amount
                for payment in outcome.payments
                if payment.payer_id in case.public.buyer_ids
            ),
            Decimal("0"),
        )
        seller_receipt = sum(
            (
                payment.amount
                for payment in outcome.payments
                if payment.payee_id in case.public.seller_ids
            ),
            Decimal("0"),
        )
        deficit = max(Decimal("0"), seller_receipt - buyer_payment)
        budget_failures.append(deficit > 0)
        scale = max(seller_receipt, Decimal("1e-12"))
        deficits.append(float(deficit / scale))
        false_trade_failures.append(
            any(case.true_values[buyer] < case.true_costs[seller] for buyer, seller in pairs)
        )

    if "payments" in spec.capabilities:
        constraint = [
            budget or ir or false_trade
            for budget, ir, false_trade in zip(
                budget_failures, ir_failures, false_trade_failures, strict=True
            )
        ]
        constraint_rate = AuditValue(fmean(constraint))
        budget_rate = AuditValue(fmean(budget_failures))
        ir_rate = AuditValue(fmean(ir_failures))
        worst_deficit = AuditValue(max(deficits, default=0.0))
    else:
        reason = "payments_unsupported"
        constraint_rate = AuditValue.na(reason)
        budget_rate = AuditValue.na(reason)
        ir_rate = AuditValue.na(reason)
        worst_deficit = AuditValue.na(reason)

    return FiniteReportAudit(
        attack_count=len(alternatives),
        mean_leakage_bits=mean_bits,
        max_leakage_ratio=max_ratio,
        constraint_failure_rate=constraint_rate,
        budget_failure_rate=budget_rate,
        ir_failure_rate=ir_rate,
        false_trade_failure_rate=AuditValue(fmean(false_trade_failures)),
        worst_deficit_ratio=worst_deficit,
        max_deviation_gain=AuditValue(float(max(gains, default=Decimal("0")))),
        profitable_deviation_count=AuditValue(sum(gain > Decimal("1e-12") for gain in gains)),
    )


__all__ = [
    "AuditValue",
    "FiniteReportAudit",
    "audit_procurement_reports",
    "audit_trading_reports",
    "public_transcript_signature",
]
