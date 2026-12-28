"""Bounded metamorphic checks for persisted reference mechanism outcomes."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping

from .headline_suite import DEFAULT_HEADLINE_SUITE, load_headline_suite
from .outcomes import parse_outcome, serialize_outcome
from .report import load_jsonl_results

OPERATORS = (
    "mapping_order",
    "participant_relabel_roundtrip",
    "monetary_unit_roundtrip",
)


@dataclass(frozen=True)
class MetamorphicCheck:
    track: str
    method_id: str
    case_id: str
    operator: str
    status: str
    expectation: str
    detail: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def _canonical(track: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    return serialize_outcome(track, parse_outcome(track, payload))


def _reverse_mappings(value: Any) -> Any:
    if isinstance(value, Mapping):
        items = list(value.items())
        return {
            str(key): _reverse_mappings(item)
            for key, item in reversed(items)
        }
    if isinstance(value, list):
        return [_reverse_mappings(item) for item in value]
    return value


def _participant_ids(track: str, payload: Mapping[str, Any]) -> tuple[str, ...]:
    if track == "valuation":
        return tuple(sorted(str(key) for key in payload.get("scores", {})))
    identifiers: set[str] = set(str(item) for item in payload.get("selected_ids", ()))
    for allocation in payload.get("allocations", ()):
        identifiers.add(str(allocation["actor_id"]))
        if allocation.get("counterparty_id") is not None:
            identifiers.add(str(allocation["counterparty_id"]))
    for payment in payload.get("payments", ()):
        identifiers.add(str(payment["payer_id"]))
        identifiers.add(str(payment["payee_id"]))
    return tuple(sorted(identifiers))


def _relabel(track: str, payload: Mapping[str, Any], mapping: Mapping[str, str]) -> dict[str, Any]:
    result = json.loads(json.dumps(payload))
    if track == "valuation":
        result["scores"] = {
            mapping.get(str(owner), str(owner)): score
            for owner, score in result["scores"].items()
        }
        return result
    result["selected_ids"] = [mapping.get(item, item) for item in result["selected_ids"]]
    for allocation in result["allocations"]:
        allocation["actor_id"] = mapping.get(
            allocation["actor_id"], allocation["actor_id"]
        )
        if allocation.get("counterparty_id") is not None:
            allocation["counterparty_id"] = mapping.get(
                allocation["counterparty_id"], allocation["counterparty_id"]
            )
    for payment in result["payments"]:
        payment["payer_id"] = mapping.get(payment["payer_id"], payment["payer_id"])
        payment["payee_id"] = mapping.get(payment["payee_id"], payment["payee_id"])
    return result


def _scale_payments(payload: Mapping[str, Any], factor: Decimal) -> dict[str, Any]:
    result = json.loads(json.dumps(payload))
    for payment in result.get("payments", ()):
        payment["amount"] = str(Decimal(str(payment["amount"])) * factor)
    return result


def audit_reference_outcomes(
    results_path: str | Path,
    suite_path: str | Path = DEFAULT_HEADLINE_SUITE,
) -> tuple[MetamorphicCheck, ...]:
    """Audit representation invariants without claiming mechanism theorems.

    Relabeling and unit scaling are round-trip checks of the evaluator-held
    outcome contract. They do not prove that rerunning a mechanism on every
    transformed input preserves its economic behavior.
    """

    suite = load_headline_suite(suite_path)
    rows = load_jsonl_results(results_path)
    expected = set(suite.method_ids)
    selected = [row for row in rows if row.method_id in expected]
    observed = Counter(row.method_id for row in selected)
    missing = sorted(expected - set(observed))
    duplicates = sorted(method for method, count in observed.items() if count != 1)
    incomplete = sorted(row.method_id for row in selected if row.status != "completed")
    if missing or duplicates or incomplete:
        raise ValueError(
            "reference outcome coverage invalid: "
            f"missing={missing} non_singleton={duplicates} incomplete={incomplete}"
        )

    checks: list[MetamorphicCheck] = []
    for row in sorted(selected, key=lambda item: (item.track, item.method_id)):
        if row.outcome is None:
            raise ValueError(f"reference outcome missing for {row.method_id}")
        canonical = _canonical(row.track, row.outcome)
        reordered = _canonical(row.track, _reverse_mappings(row.outcome))
        checks.append(
            MetamorphicCheck(
                row.track,
                row.method_id,
                row.case_id,
                "mapping_order",
                "passed" if reordered == canonical else "failed",
                "canonical outcome is invariant to mapping insertion order",
                "canonical_equal" if reordered == canonical else "canonical_mismatch",
            )
        )

        ids = _participant_ids(row.track, canonical)
        forward = {identifier: f"actor-{index:03d}" for index, identifier in enumerate(ids)}
        inverse = {value: key for key, value in forward.items()}
        roundtrip = _relabel(
            row.track, _relabel(row.track, canonical, forward), inverse
        )
        roundtrip = _canonical(row.track, roundtrip)
        checks.append(
            MetamorphicCheck(
                row.track,
                row.method_id,
                row.case_id,
                "participant_relabel_roundtrip",
                "passed" if roundtrip == canonical else "failed",
                "participant identifiers survive a bijective relabel round trip",
                "canonical_equal" if roundtrip == canonical else "canonical_mismatch",
            )
        )

        if row.track == "valuation":
            checks.append(
                MetamorphicCheck(
                    row.track,
                    row.method_id,
                    row.case_id,
                    "monetary_unit_roundtrip",
                    "not_applicable",
                    "valuation scores are not declared monetary payments",
                    "track_has_no_payment_unit_contract",
                )
            )
        else:
            scaled = _scale_payments(canonical, Decimal("100"))
            roundtrip = _scale_payments(scaled, Decimal("0.01"))
            semantic_equal = (
                parse_outcome(row.track, roundtrip)
                == parse_outcome(row.track, canonical)
            )
            checks.append(
                MetamorphicCheck(
                    row.track,
                    row.method_id,
                    row.case_id,
                    "monetary_unit_roundtrip",
                    "passed" if semantic_equal else "failed",
                    "payment amounts survive a positive currency-unit round trip",
                    "semantic_equal" if semantic_equal else "semantic_mismatch",
                )
            )
    return tuple(checks)


def write_metamorphic_audit(
    results_path: str | Path,
    output_path: str | Path,
    *,
    suite_path: str | Path = DEFAULT_HEADLINE_SUITE,
) -> dict[str, Any]:
    checks = audit_reference_outcomes(results_path, suite_path)
    status_counts = dict(sorted(Counter(check.status for check in checks).items()))
    payload = {
        "schema_version": "1.0",
        "audit_kind": "reference_outcome_metamorphic_contract",
        "passed": status_counts.get("failed", 0) == 0,
        "claim_boundary": (
            "Outcome representation metrology only; this is not a proof of "
            "mechanism correctness, incentive compatibility, or input-level invariance."
        ),
        "headline_method_count": len({check.method_id for check in checks}),
        "operator_count": len(OPERATORS),
        "status_counts": status_counts,
        "checks": [check.to_dict() for check in checks],
    }
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return payload


__all__ = [
    "MetamorphicCheck",
    "OPERATORS",
    "audit_reference_outcomes",
    "write_metamorphic_audit",
]
