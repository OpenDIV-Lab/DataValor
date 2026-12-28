"""Portable, non-pickle case snapshots for replaying the historical outcomes.

Saved numerical arrays retain source-specific data terms. A cached replay
recomputes outcome metrics, not source collection or all mechanism executions.
"""

from __future__ import annotations

import hashlib
import itertools
import json
from dataclasses import fields
from decimal import Decimal
from pathlib import Path

import numpy as np

from .data import OwnerDataset
from .models import ProcurementCase, ProcurementInput, TradeCase, TradeInput, ValuationCase
from .oracle_certification import verify_oracle_certificate
from .reference_evaluation import audit_reference_results
from .report import load_jsonl_results


def _subsets(owners):
    return (s for n in range(len(owners) + 1) for s in itertools.combinations(owners, n))


def _rows(dataset, owners):
    return tuple(sorted(r for owner in owners for r in dataset.owner_rows[owner]))


def save_cases(cases, destination: Path):
    destination.mkdir(parents=True, exist_ok=True)
    datasets = {}

    def encode(value):
        if isinstance(value, OwnerDataset):
            key = str(len(datasets))
            for k, d in datasets.items():
                if d is value:
                    return {"__dataset__": k}
            datasets[key] = value
            return {"__dataset__": key}
        if isinstance(value, Decimal):
            return {"__decimal__": str(value)}
        if isinstance(value, tuple):
            return {"__tuple__": [encode(x) for x in value]}
        if isinstance(value, dict):
            return {k: encode(v) for k, v in value.items()}
        if isinstance(value, list):
            return [encode(x) for x in value]
        if isinstance(value, np.generic):
            return value.item()
        return value

    records = {}
    for track, bank in cases.items():
        records[track] = []
        for case in bank:
            record = {
                f.name: encode(getattr(case, f.name))
                for f in fields(case)
                if f.name not in {"utility", "public"}
            }
            if track != "valuation":
                record["public"] = {
                    f.name: encode(getattr(case.public, f.name))
                    for f in fields(case.public)
                    if f.name != "utility"
                }
            records[track].append(record)
    descriptions = {}
    for key, dataset in datasets.items():
        arrays = {
            f.name: getattr(dataset, f.name)
            for f in fields(dataset)
            if isinstance(getattr(dataset, f.name), np.ndarray)
        }
        if any(x.dtype.hasobject for x in arrays.values()):
            raise ValueError("object arrays are not a safe portable snapshot")
        np.savez_compressed(destination / f"dataset-{key}.npz", **arrays)
        metadata = {
            f.name: encode(getattr(dataset, f.name))
            for f in fields(dataset)
            if f.name not in arrays and not f.name.startswith("_")
        }
        caches = {}
        for name, cache in [
            ("validation", dataset._validation_cache),
            ("test", dataset._test_cache),
        ]:
            caches[name] = [
                [list(s), cache[_rows(dataset, s)]]
                for s in _subsets(dataset.owner_ids)
                if _rows(dataset, s) in cache
            ]
        descriptions[key] = dict(metadata=metadata, caches=caches)
    payload = dict(
        schema_version="1.0",
        kind="historical_case_snapshot",
        cases=records,
        datasets=descriptions,
        scope="Source-reconstructed case inputs and cached utility values, validated against frozen raw outcome metrics. Not a newly executed historical mechanism study.",
    )
    (destination / "cases.json").write_text(json.dumps(payload, sort_keys=True, indent=2) + "\n")
    inventory = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(destination.iterdir())
        if p.is_file() and p.name != "snapshot_manifest.json"
    }
    (destination / "snapshot_manifest.json").write_text(
        json.dumps(inventory, sort_keys=True, indent=2) + "\n"
    )


def load_cases(destination: Path, *, refit=False):
    inventory = json.loads((destination / "snapshot_manifest.json").read_text())
    for name, digest in inventory.items():
        if (
            Path(name).name != name
            or hashlib.sha256((destination / name).read_bytes()).hexdigest() != digest
        ):
            raise ValueError("snapshot hash mismatch: " + name)
    payload = json.loads((destination / "cases.json").read_text())
    datasets = {}

    def decode(value):
        if isinstance(value, dict):
            if set(value) == {"__dataset__"}:
                return datasets[value["__dataset__"]]
            if set(value) == {"__decimal__"}:
                return Decimal(value["__decimal__"])
            if set(value) == {"__tuple__"}:
                return tuple(decode(x) for x in value["__tuple__"])
            return {k: decode(v) for k, v in value.items()}
        if isinstance(value, list):
            return [decode(x) for x in value]
        return value

    for key, description in payload["datasets"].items():
        with np.load(destination / f"dataset-{key}.npz", allow_pickle=False) as raw:
            arrays = {k: raw[k] for k in raw.files}
        d = OwnerDataset(**decode(description["metadata"]), **arrays)
        datasets[key] = d
        if not refit:
            for name, rows in description["caches"].items():
                cache = d._test_cache if name == "test" else d._validation_cache
                cache.update({_rows(d, s): v for s, v in rows})
    result = {}
    for track, bank in payload["cases"].items():
        restored = []
        for record in bank:
            r = decode(record)
            if track == "valuation":
                d = r["metadata"]["owner_dataset"]
                restored.append(ValuationCase(**r, utility=d.utility_for_owners))
            elif track == "procurement":
                d = r["metadata"]["owner_dataset"]
                public = ProcurementInput(**r.pop("public"), utility=d.utility_for_owners)
                restored.append(ProcurementCase(**r, public=public))
            else:
                restored.append(
                    TradeCase(
                        **{k: v for k, v in r.items() if k != "public"},
                        public=TradeInput(**r["public"]),
                    )
                )
        result[track] = tuple(restored)
    return result


HISTORICAL_DEPENDENT_IDS = frozenset(
    {
        "allocation_monotonicity_violation",
        "critical_payment_gap",
        "max_deviation_gain",
        "profitable_deviation_count",
        "runtime_seconds",
        "trading_max_deviation_gain",
    }
)


def historical_evaluators():
    from . import _historical_metrics_v03 as frozen

    def adapt(function):
        def evaluate(*args, **kwargs):
            return {k: v.to_dict() for k, v in function(*args, **kwargs).items()}

        return evaluate

    return {
        track: adapt(getattr(frozen, "evaluate_" + track + "_metrics"))
        for track in ["valuation", "procurement", "trading"]
    }


def verify_historical(wave: Path, *, refit=False):
    rows = load_jsonl_results(wave / "raw_results.jsonl")
    cases = load_cases(wave / "case_snapshot", refit=refit)
    audit = audit_reference_results(
        rows,
        cases=cases,
        metric_evaluators=historical_evaluators(),
        execution_dependent_metric_ids=HISTORICAL_DEPENDENT_IDS,
    ).to_dict()
    current = audit_reference_results(rows, cases=cases).to_dict()
    saved = json.loads((wave / "reference_outcome_audit.json").read_text())
    inventory_ok = (
        hashlib.sha256((wave / "raw_results.jsonl").read_bytes()).hexdigest()
        == saved["result_sha256"]
    )
    matching = all(json.loads(json.dumps(audit[k])) == saved[k] for k in audit)
    oracle = verify_oracle_certificate(wave / "oracle_certificate.json")
    return dict(
        valid=audit["passed"] and matching and inventory_ok and oracle["valid"],
        audit=audit,
        current_evaluator_audit=current,
        historical_evaluator_commit="901c0640a6a0e7d2593293dfb9526fed4842b392",
        original_audit_exactly_reproduced=matching,
        original_result_hash_verified=inventory_ok,
        oracle=oracle,
        verification_mode="source_case_model_refit"
        if refit
        else "cached_case_outcome_metric_recomputation",
        scope="Recompute saved outcomes and finite reference certificates. This is not mechanism re-execution, new data collection, or external reproduction.",
    )
