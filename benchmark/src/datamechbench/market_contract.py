"""Shared structural and payment-evidence rules for market outcomes.

A missing receipt is unknown, not a zero payment. Explicit zero receipts count
as evidence; several receipts for one participant are aggregated before IR.
TradeInput describes single-unit participants, so repeated matching is invalid.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from .models import MarketOutcome, ProcurementInput, TradeInput


def validate_market_structure(case: ProcurementInput | TradeInput, output: MarketOutcome) -> None:
    selected = set(output.selected_ids)
    if len(selected) != len(output.selected_ids):
        raise ValueError("selected IDs must be unique")
    sellers = set(case.seller_ids)
    buyers = set(case.buyer_ids) if isinstance(case, TradeInput) else {"buyer"}
    if isinstance(case, TradeInput) and buyers & sellers:
        raise ValueError("buyer and seller roles must be disjoint")
    public = sellers | buyers if isinstance(case, TradeInput) else sellers
    if not selected <= public:
        raise ValueError("unknown selected IDs")
    actors = []
    counterparties = []
    for row in output.allocations:
        if not row.quantity.is_finite() or row.quantity <= 0:
            raise ValueError("allocation quantity must be finite and positive")
        if isinstance(case, ProcurementInput):
            if row.actor_id not in selected or row.counterparty_id not in {None, "buyer"}:
                raise ValueError("procurement allocation roles or selection disagree")
        else:
            if row.actor_id not in buyers or row.counterparty_id not in sellers:
                raise ValueError("trading allocation must match buyer to seller")
            if row.quantity != 1:
                raise ValueError("TradeInput permits one unit per participant")
            if row.product_ids and set(row.product_ids) != {case.product_id}:
                raise ValueError("trading allocation has unknown product")
        actors.append(row.actor_id)
        counterparties.append(row.counterparty_id)
    if len(actors) != len(set(actors)):
        raise ValueError("participant allocated more than once")
    if isinstance(case, TradeInput):
        if len(counterparties) != len(set(counterparties)):
            raise ValueError("seller allocated more than once")
        if selected != set(actors) | set(counterparties):
            raise ValueError("trading selection and allocation disagree")
    elif output.allocations and set(actors) != selected:
        raise ValueError("procurement selection and allocation disagree")
    for payment in output.payments:
        if not payment.amount.is_finite() or payment.amount < 0:
            raise ValueError("payment amount must be finite and non-negative")
        if isinstance(case, ProcurementInput):
            if payment.payer_id not in {"buyer", "platform"} or payment.payee_id not in selected:
                raise ValueError("procurement payment roles or selection disagree")
        else:
            if payment.payer_id not in buyers | {"platform"} or payment.payee_id not in sellers | {
                "platform"
            }:
                raise ValueError("trading payment roles or matching disagree")
            if payment.payer_id == payment.payee_id:
                raise ValueError("self payment is invalid")
            if payment.product_ids and set(payment.product_ids) != {case.product_id}:
                raise ValueError("trading payment has unknown product")


def payment_totals(output: MarketOutcome):
    outgoing = defaultdict(lambda: Decimal(0))
    incoming = defaultdict(lambda: Decimal(0))
    for payment in output.payments:
        outgoing[payment.payer_id] += payment.amount
        incoming[payment.payee_id] += payment.amount
    return dict(outgoing), dict(incoming)


def procurement_payment_complete(output: MarketOutcome, capabilities):
    _, incoming = payment_totals(output)
    return set(incoming) == set(output.selected_ids) and bool(
        output.selected_ids
        or output.payments
        or {"payments", "truthful_payments"} & set(capabilities)
    )


def trading_payment_complete(output: MarketOutcome, capabilities):
    outgoing, incoming = payment_totals(output)
    buyers = {a.actor_id for a in output.allocations}
    sellers = {a.counterparty_id for a in output.allocations}
    return (
        buyers <= set(outgoing)
        and sellers <= set(incoming)
        and bool(output.allocations or output.payments or "payments" in capabilities)
    )
