"""Fail-closed schema for track-native resource scaling experiments."""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal
import json
import tracemalloc
from collections import Counter
from pathlib import Path
from typing import Any, Mapping

import yaml

from .data import OwnerDataset, load_owner_dataset
from .headline_suite import TRACKS, load_headline_suite
from .models import (
    ProcurementCase,
    ProcurementInput,
    TradeCase,
    TradeInput,
    ValuationCase,
)
from .runner import BenchmarkConfig, run_benchmark


@dataclass(frozen=True)
class ScalingPoint:
    scale_id: str
    participant_count: int
    tier: str


@dataclass(frozen=True)
class TrackScalingContract:
    track: str
    scale_axis: str
    resource_metrics: tuple[str, ...]
    method_ids_by_tier: Mapping[str, tuple[str, ...]]
    points: tuple[ScalingPoint, ...]

    @property
    def method_ids(self) -> tuple[str, ...]:
        """Headline-complete method set used by the exact tier."""

        return self.method_ids_by_tier["exact"]


@dataclass(frozen=True)
class ScalingLadder:
    ladder_id: str
    no_cross_track_composite: bool
    claim_boundary: str
    tiers: Mapping[str, str]
    tracks: Mapping[str, TrackScalingContract]

    @property
    def method_ids(self) -> tuple[str, ...]:
        return tuple(
            method_id
            for track in TRACKS
            for method_id in self.tracks[track].method_ids
        )


def _mapping(raw: Any, label: str) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ValueError(f"{label} must be a mapping")
    return {str(key): value for key, value in raw.items()}


def _nonempty(raw: Any, label: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return raw.strip()


def _strings(raw: Any, label: str) -> tuple[str, ...]:
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"{label} must be a non-empty list")
    values = tuple(_nonempty(item, label) for item in raw)
    if len(set(values)) != len(values):
        raise ValueError(f"{label} contains duplicates")
    return values


def load_scaling_ladder(path: str | Path) -> ScalingLadder:
    raw = _mapping(yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}, "ladder")
    if raw.get("schema_version") != "2.0":
        raise ValueError("unsupported scaling-ladder schema_version")
    prohibited = {"composite_score", "overall_score", "ranking"}.intersection(raw)
    if prohibited or raw.get("no_cross_track_composite") is not True:
        raise ValueError("cross-track composite scaling scores are prohibited")
    raw_tracks = _mapping(raw.get("tracks"), "tracks")
    if set(raw_tracks) != set(TRACKS):
        raise ValueError("scaling ladder must define all three tracks")

    raw_tiers = _mapping(raw.get("tiers"), "tiers")
    if tuple(raw_tiers) != ("exact", "research", "practical"):
        raise ValueError("scaling tiers must be exact, research, and practical in order")
    tiers = {
        tier: _nonempty(_mapping(item, f"tiers.{tier}").get("interpretation"), f"tiers.{tier}.interpretation")
        for tier, item in raw_tiers.items()
    }

    tracks: dict[str, TrackScalingContract] = {}
    for track in TRACKS:
        record = _mapping(raw_tracks[track], f"tracks.{track}")
        raw_methods = _mapping(
            record.get("method_ids_by_tier"), f"tracks.{track}.method_ids_by_tier"
        )
        if tuple(raw_methods) != tuple(tiers):
            raise ValueError(f"tracks.{track} must define all three tier method sets")
        methods_by_tier = {
            tier: _strings(methods, f"tracks.{track}.method_ids_by_tier.{tier}")
            for tier, methods in raw_methods.items()
        }
        metrics = _strings(
            record.get("resource_metrics"), f"tracks.{track}.resource_metrics"
        )
        raw_points = record.get("points")
        if not isinstance(raw_points, list) or len(raw_points) < 3:
            raise ValueError(f"tracks.{track}.points must contain at least three sizes")
        points = []
        for index, item in enumerate(raw_points):
            point = _mapping(item, f"tracks.{track}.points[{index}]")
            count = point.get("participant_count")
            if isinstance(count, bool) or not isinstance(count, int) or count < 2:
                raise ValueError(f"tracks.{track}.points[{index}] has invalid participant_count")
            points.append(
                ScalingPoint(
                    _nonempty(point.get("scale_id"), "scale_id"),
                    count,
                    _nonempty(point.get("tier"), "tier"),
                )
            )
        counts = [point.participant_count for point in points]
        if counts != sorted(set(counts)):
            raise ValueError(f"tracks.{track}.points must be strictly increasing")
        point_tiers = [point.tier for point in points]
        if set(point_tiers) != set(tiers):
            raise ValueError(f"tracks.{track}.points must cover all scaling tiers")
        if any(tier not in tiers for tier in point_tiers):
            raise ValueError(f"tracks.{track}.points contains an unknown tier")
        tracks[track] = TrackScalingContract(
            track=track,
            scale_axis=_nonempty(record.get("scale_axis"), f"tracks.{track}.scale_axis"),
            resource_metrics=metrics,
            method_ids_by_tier=methods_by_tier,
            points=tuple(points),
        )

    suite = load_headline_suite()
    expected = set(suite.method_ids)
    observed = {method for contract in tracks.values() for method in contract.method_ids}
    if observed != expected or len(observed) != len(tuple(
        method for contract in tracks.values() for method in contract.method_ids
    )):
        raise ValueError(
            "headline method coverage mismatch: "
            f"missing={sorted(expected - observed)} extra={sorted(observed - expected)}"
        )
    for track in TRACKS:
        if tracks[track].method_ids != suite.flagships[track].method_ids:
            raise ValueError(f"headline method coverage/order mismatch for {track}")
        exact = set(tracks[track].method_ids_by_tier["exact"])
        for tier in ("research", "practical"):
            extra = set(tracks[track].method_ids_by_tier[tier]) - exact
            if extra:
                raise ValueError(
                    f"{track}/{tier} must be a scalable subset of exact headline methods; "
                    f"extra={sorted(extra)}"
                )
    return ScalingLadder(
        ladder_id=_nonempty(raw.get("ladder_id"), "ladder_id"),
        no_cross_track_composite=True,
        claim_boundary=_nonempty(raw.get("claim_boundary"), "claim_boundary"),
        tiers=tiers,
        tracks=tracks,
    )


def _owner_dataset_at_size(count: int) -> OwnerDataset:
    source = load_owner_dataset(seed=1701)
    if count <= len(source.owner_ids):
        owners = source.owner_ids[:count]
        old_rows = sorted(row for owner in owners for row in source.owner_rows[owner])
        remap = {old: new for new, old in enumerate(old_rows)}
        owner_rows = {
            owner: tuple(remap[row] for row in source.owner_rows[owner])
            for owner in owners
        }
        train_indices = source.train_indices[old_rows]
        x_train = source.x_train[old_rows]
        y_train = source.y_train[old_rows]
    else:
        if count > len(source.x_train):
            raise ValueError("owner_count cannot exceed available deterministic training rows")
        owners = tuple(f"scale-owner-{index:04d}" for index in range(count))
        owner_lists = {owner: [] for owner in owners}
        for label in sorted(set(int(value) for value in source.y_train)):
            rows = [index for index, value in enumerate(source.y_train) if int(value) == label]
            for offset, row in enumerate(rows):
                owner_lists[owners[offset % count]].append(row)
        owner_rows = {owner: tuple(rows) for owner, rows in owner_lists.items()}
        if any(not rows for rows in owner_rows.values()):
            raise ValueError("deterministic owner partition produced an empty owner")
        train_indices = source.train_indices
        x_train = source.x_train
        y_train = source.y_train
    return replace(
        source,
        dataset_id=f"{source.dataset_id}-scaling-n{count}",
        train_indices=train_indices,
        x_train=x_train,
        y_train=y_train,
        owner_rows=owner_rows,
        noise_rates={owner: 0.0 for owner in owners},
        duplicate_of={},
        dataset_hash=f"scaling-owner-count-{count}",
    )


def _valuation_case(point: ScalingPoint) -> ValuationCase:
    dataset = _owner_dataset_at_size(point.participant_count)
    return ValuationCase(
        case_id=point.scale_id,
        owner_ids=dataset.owner_ids,
        utility=lambda coalition: dataset.utility_for_owners(coalition),
        case_type="real_owner_data",
        metadata={
            "benchmark_setting": "V-RESOURCE-SCALING",
            "owner_dataset": dataset,
            "scale_id": point.scale_id,
            "participant_count": point.participant_count,
        },
    )


def _procurement_case(point: ScalingPoint) -> ProcurementCase:
    sellers = tuple(f"seller-{index:02d}" for index in range(point.participant_count))
    costs = {seller: Decimal("1") for seller in sellers}
    values = {seller: float(index + 1) for index, seller in enumerate(sellers)}

    def utility(selected: tuple[str, ...]) -> float:
        return float(sum(values[seller] for seller in set(selected)))

    budget = Decimal(max(2, point.participant_count // 2))
    optimum_count = int(budget)
    exact_optimum = tuple(sellers[-optimum_count:])
    public = ProcurementInput(
        seller_ids=sellers,
        reported_costs=costs,
        budget=budget,
        utility=utility,
        seller_values=values,
        metadata={
            "utility_class": "additive_public_values",
            "mechanism_utility": "public_additive_values",
            "scale_id": point.scale_id,
        },
    )
    return ProcurementCase(
        case_id=point.scale_id,
        public=public,
        true_costs=costs,
        case_type="analytic",
        metadata={
            "benchmark_setting": "P-RESOURCE-SCALING",
            "scale_id": point.scale_id,
            "participant_count": point.participant_count,
            # The additive/unit-cost construction has a closed-form optimum;
            # declaring it avoids exponential evaluator work at stress sizes.
            "exact_optimum": exact_optimum,
            "exact_opt_utility": utility(exact_optimum),
        },
        attack_labels={seller: "truthful" for seller in sellers},
    )


def _trading_case(point: ScalingPoint) -> TradeCase:
    count = point.participant_count
    buyers = tuple(f"buyer-{index:02d}" for index in range(count))
    sellers = tuple(f"seller-{index:02d}" for index in range(count))
    bids = {
        buyer: Decimal("1.0") - Decimal(index) / Decimal(max(2, count * 4))
        for index, buyer in enumerate(buyers)
    }
    asks = {
        seller: Decimal("0.1") + Decimal(index) / Decimal(max(2, count * 4))
        for index, seller in enumerate(sellers)
    }
    public = TradeInput(
        product_id=f"{point.scale_id}-data-access",
        buyer_ids=buyers,
        seller_ids=sellers,
        bids=bids,
        asks=asks,
        metadata={"scale_id": point.scale_id},
    )
    return TradeCase(
        case_id=point.scale_id,
        public=public,
        true_values=bids,
        true_costs=asks,
        case_type="double_auction",
        metadata={
            "benchmark_setting": "T-RESOURCE-SCALING",
            "scale_id": point.scale_id,
            "participant_count": point.participant_count,
        },
        attack_labels={actor: "truthful" for actor in (*buyers, *sellers)},
    )


def build_scaling_rows(ladder: ScalingLadder) -> tuple[dict[str, Any], ...]:
    """Execute every headline mechanism on the frozen track-native ladder."""

    rows = []
    factories = {
        "valuation": _valuation_case,
        "procurement": _procurement_case,
        "trading": _trading_case,
    }
    for track in TRACKS:
        contract = ladder.tracks[track]
        for point in contract.points:
            case = factories[track](point)
            for method_id in contract.method_ids_by_tier[point.tier]:
                config = BenchmarkConfig(
                    name=f"{ladder.ladder_id}-{point.scale_id}-{method_id}",
                    output_dir="benchmark/outputs/resource-scaling",
                    seeds=(1701,),
                    methods={track: {method_id: {}}},
                    case_ids={track: (case.case_id,)},
                    strategic_audit=False,
                )
                tracemalloc.start()
                results = run_benchmark(config, cases={track: (case,)})
                _, peak_memory = tracemalloc.get_traced_memory()
                tracemalloc.stop()
                if len(results) != 1:
                    raise ValueError(
                        f"scaling execution expected one result for {track}/{method_id}/{point.scale_id}"
                    )
                result = results[0]
                outcome = result.outcome or {}
                if track == "valuation":
                    usage = {"utility_calls": outcome.get("utility_calls")}
                else:
                    usage = dict(outcome.get("diagnostics", {}).get("resource_usage", {}))
                usage.update(
                    {
                        "runtime_seconds": result.runtime_seconds,
                        "peak_memory_bytes": peak_memory,
                    }
                )
                normalized_usage = {
                    metric: usage.get(metric) for metric in contract.resource_metrics
                }
                rows.append(
                    {
                        "track": track,
                        "method_id": method_id,
                        "case_id": result.case_id,
                        "scale_id": point.scale_id,
                        "tier": point.tier,
                        "participant_count": point.participant_count,
                        "synthetic_stress_case": point.tier != "exact",
                        "status": result.status,
                        "error": result.error,
                        "resource_usage": normalized_usage,
                    }
                )
    expected_rows = sum(
        sum(len(contract.method_ids_by_tier[point.tier]) for point in contract.points)
        for contract in ladder.tracks.values()
    )
    if len(rows) != expected_rows:
        raise ValueError(f"scaling execution incomplete: expected={expected_rows} observed={len(rows)}")
    return tuple(rows)


def write_scaling_audit(
    catalog_path: str | Path, output_path: str | Path
) -> dict[str, Any]:
    ladder = load_scaling_ladder(catalog_path)
    rows = build_scaling_rows(ladder)
    statuses = dict(sorted(Counter(str(row["status"]) for row in rows).items()))
    missing_resources = [
        f"{row['track']}:{row['method_id']}:{row['scale_id']}:{metric}"
        for row in rows
        for metric, value in row["resource_usage"].items()
        if value is None
    ]
    payload = {
        "schema_version": "2.0",
        "audit_kind": "track_native_resource_scaling",
        "ladder_id": ladder.ladder_id,
        "passed": statuses == {"completed": len(rows)} and not missing_resources,
        "claim_boundary": ladder.claim_boundary,
        "cross_track_composite": None,
        "headline_method_count": len(ladder.method_ids),
        "tiers": dict(ladder.tiers),
        "row_count": len(rows),
        "status_counts": statuses,
        "missing_resources": missing_resources,
        "rows": list(rows),
    }
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return payload


__all__ = [
    "ScalingLadder",
    "ScalingPoint",
    "TrackScalingContract",
    "build_scaling_rows",
    "load_scaling_ladder",
    "write_scaling_audit",
]
