from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from datamechbench.scaling_contract import (
    build_scaling_rows,
    load_scaling_ladder,
    write_scaling_audit,
)
import datamechbench.scaling_contract as scaling_contract


BENCHMARK_ROOT = Path(__file__).parents[1]
CATALOG = BENCHMARK_ROOT / "catalog" / "scaling_ladder.yaml"


def test_scaling_ladder_covers_headlines_and_three_explicit_scale_tiers() -> None:
    ladder = load_scaling_ladder(CATALOG)

    assert set(ladder.tracks) == {"valuation", "procurement", "trading"}
    assert len(ladder.method_ids) == 17
    assert tuple(ladder.tiers) == ("exact", "research", "practical")
    assert all(len(track.points) >= 5 for track in ladder.tracks.values())
    assert all(
        {point.tier for point in track.points} == set(ladder.tiers)
        for track in ladder.tracks.values()
    )
    assert ladder.tracks["valuation"].resource_metrics == (
        "runtime_seconds",
        "peak_memory_bytes",
        "utility_calls",
    )
    assert ladder.tracks["procurement"].resource_metrics == (
        "runtime_seconds",
        "peak_memory_bytes",
        "utility_oracle_calls",
    )
    assert ladder.tracks["trading"].resource_metrics == (
        "runtime_seconds",
        "peak_memory_bytes",
        "submitted_reports",
        "clearing_passes",
    )


def test_scaling_ladder_rejects_cross_track_composite(tmp_path: Path) -> None:
    payload = yaml.safe_load(CATALOG.read_text(encoding="utf-8"))
    payload["composite_score"] = "mean_normalized_cost"
    changed = tmp_path / "bad.yaml"
    changed.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    with pytest.raises(ValueError, match="composite"):
        load_scaling_ladder(changed)


def test_scaling_ladder_rejects_missing_headline_method(tmp_path: Path) -> None:
    payload = yaml.safe_load(CATALOG.read_text(encoding="utf-8"))
    payload["tracks"]["trading"]["method_ids_by_tier"]["exact"].pop()
    changed = tmp_path / "bad.yaml"
    changed.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    with pytest.raises(ValueError, match="headline method coverage"):
        load_scaling_ladder(changed)


def test_scaling_ladder_rejects_non_headline_stress_tier_method(tmp_path: Path) -> None:
    payload = yaml.safe_load(CATALOG.read_text(encoding="utf-8"))
    payload["tracks"]["procurement"]["method_ids_by_tier"]["practical"] = [
        "uniform_posted_offer"
    ]
    changed = tmp_path / "bad.yaml"
    changed.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    with pytest.raises(ValueError, match="subset of exact headline"):
        load_scaling_ladder(changed)


def test_scaling_runner_executes_complete_exact_and_declared_scalable_tiers() -> None:
    ladder = load_scaling_ladder(CATALOG)

    rows = build_scaling_rows(ladder)

    assert len(rows) == 77
    assert all(row["status"] == "completed" for row in rows)
    exact_pairs = {
        (row["track"], row["method_id"]) for row in rows if row["tier"] == "exact"
    }
    assert len(exact_pairs) == 17
    assert len({(row["track"], row["method_id"]) for row in rows}) == 17
    assert {row["tier"] for row in rows} == {"exact", "research", "practical"}
    assert all(all(value is not None for value in row["resource_usage"].values()) for row in rows)
    assert all(row["synthetic_stress_case"] == (row["tier"] != "exact") for row in rows)
    assert max(row["participant_count"] for row in rows if row["track"] == "valuation") == 128
    assert max(row["participant_count"] for row in rows if row["track"] == "procurement") == 24
    assert max(row["participant_count"] for row in rows if row["track"] == "trading") == 1024


def test_scaling_writer_records_track_native_vectors(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "scaling.json"
    rows = tuple(
        {
            "track": "valuation",
            "method_id": "shapley_exact",
            "case_id": f"case-{index}",
            "scale_id": f"case-{index}",
            "tier": "exact",
            "participant_count": 4,
            "synthetic_stress_case": False,
            "status": "completed",
            "error": None,
            "resource_usage": {
                "runtime_seconds": 0.1,
                "peak_memory_bytes": 1024,
                "utility_calls": 16,
            },
        }
        for index in range(77)
    )
    monkeypatch.setattr(scaling_contract, "build_scaling_rows", lambda ladder: rows)

    payload = write_scaling_audit(CATALOG, target)

    assert payload["passed"] is True
    assert payload["row_count"] == 77
    assert payload["headline_method_count"] == 17
    assert payload["cross_track_composite"] is None
    assert tuple(payload["tiers"]) == ("exact", "research", "practical")
    assert target.is_file()
