from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal

from datamechbench.adversarial_audit import (
    audit_procurement_reports,
    audit_trading_reports,
)
from datamechbench.metrics import evaluate_procurement_metrics, evaluate_trading_metrics
from datamechbench.models import (
    AllocationRecord,
    MarketOutcome,
    MethodSpec,
    PaymentRecord,
    ProcurementCase,
    ProcurementInput,
    TradeCase,
    TradeInput,
)


def _spec(track: str) -> MethodSpec:
    return MethodSpec(
        method_id=f"test_{track}",
        track=track,
        role="method",
        source="test",
        version="1",
        capabilities=frozenset(
            {"allocations", "payments", "strategic_reports", "truthful_payments"}
        ),
        supported_case_types=frozenset({"analytic", "double_auction"}),
    )


def _procurement_case() -> ProcurementCase:
    costs = {"s0": Decimal("1"), "s1": Decimal("1")}
    public = ProcurementInput(
        seller_ids=tuple(costs),
        reported_costs=costs,
        budget=Decimal("2"),
        utility=lambda selected: float(len(set(selected))),
        seller_values={"s0": 1.0, "s1": 1.0},
    )
    return ProcurementCase("privacy-p", public, costs, "analytic")


@dataclass
class _ProcurementTranscriptMethod:
    mode: str
    spec: MethodSpec = _spec("procurement")

    def allocate(self, case: ProcurementInput, seed: int) -> MarketOutcome:
        del seed
        payments = []
        for seller in case.seller_ids:
            report = case.reported_costs[seller]
            if self.mode == "constant":
                amount = Decimal("1")
            elif self.mode == "partial":
                amount = Decimal("1") if report < Decimal("1") else Decimal("2")
            else:
                amount = report
            payments.append(PaymentRecord("buyer", seller, amount, "audit", (seller,)))
        return MarketOutcome(
            selected_ids=case.seller_ids,
            allocations=tuple(
                AllocationRecord(seller, "buyer", (seller,)) for seller in case.seller_ids
            ),
            payments=tuple(payments),
        )


def test_procurement_transcript_leakage_spans_zero_partial_and_full() -> None:
    case = _procurement_case()
    audits = {}
    for mode in ("constant", "partial", "full"):
        method = _ProcurementTranscriptMethod(mode)
        audits[mode] = audit_procurement_reports(
            case, method.allocate(case.public, 0), method.spec, method, 0
        )

    assert audits["constant"].max_leakage_ratio.value == 0.0
    assert 0.0 < audits["partial"].mean_leakage_bits.value < math.log2(5)
    assert 0.0 < audits["partial"].max_leakage_ratio.value < 1.0
    assert audits["full"].max_leakage_ratio.value == 1.0


def test_procurement_attack_audit_detects_budget_and_ir_failures() -> None:
    case = _procurement_case()
    method = _ProcurementTranscriptMethod("full")
    output = method.allocate(case.public, 0)

    audit = audit_procurement_reports(case, output, method.spec, method, 0)
    metrics = evaluate_procurement_metrics(
        case, output, method.spec, method=method, seed=0
    )

    assert audit.attack_count == 10
    assert 0.0 < audit.budget_failure_rate.value < 1.0
    assert 0.0 < audit.ir_failure_rate.value < 1.0
    assert audit.constraint_failure_rate.value >= audit.budget_failure_rate.value
    assert metrics["empirical_report_leakage_ratio_max"].value == 1.0
    assert metrics["adversarial_constraint_failure_rate"].value > 0.0


@dataclass
class _TradingTranscriptMethod:
    spec: MethodSpec = _spec("trading")

    def clear(self, case: TradeInput, seed: int) -> MarketOutcome:
        del seed
        buyer, seller = case.buyer_ids[0], case.seller_ids[0]
        price = case.bids[buyer]
        return MarketOutcome(
            selected_ids=(buyer, seller),
            allocations=(AllocationRecord(buyer, seller, (case.product_id,)),),
            payments=(PaymentRecord(buyer, seller, price, "audit", (case.product_id,)),),
        )


def test_trading_attack_audit_is_routed_to_metrics() -> None:
    public = TradeInput(
        product_id="d0",
        buyer_ids=("b0",),
        seller_ids=("s0",),
        bids={"b0": Decimal("2")},
        asks={"s0": Decimal("1")},
    )
    case = TradeCase(
        "privacy-t",
        public,
        true_values={"b0": Decimal("2")},
        true_costs={"s0": Decimal("1")},
        case_type="double_auction",
    )
    method = _TradingTranscriptMethod()
    output = method.clear(public, 0)

    audit = audit_trading_reports(case, output, method.spec, method, 0)
    metrics = evaluate_trading_metrics(case, output, method.spec, method=method, seed=0)

    assert audit.attack_count == 10
    assert audit.max_leakage_ratio.value == 1.0
    assert audit.ir_failure_rate.value > 0.0
    assert metrics["empirical_report_leakage_ratio_max"].value == 1.0
    assert metrics["adversarial_ir_failure_rate"].value > 0.0

