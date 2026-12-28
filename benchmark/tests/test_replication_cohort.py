from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import yaml
from datamechbench.data import load_owner_dataset
from datamechbench.replication import (
    analyze_replication_wave,
)
from datamechbench.settings.heldout import make_heldout_valuation_cases

REPOSITORY_ROOT = Path(__file__).parents[2]
BENCHMARK_ROOT = REPOSITORY_ROOT / "benchmark"
def _load_script(name: str):
    path = BENCHMARK_ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location(f"test_{name.removesuffix('.py')}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_v2_valuation_cases_honor_explicit_block_ids() -> None:
    dataset = load_owner_dataset(seed=1701, dataset_name="wine")

    cases = make_heldout_valuation_cases(
        {"new-source": dataset},
        independent_blocks={"new-source": "VR2-explicit"},
    )

    assert len(cases) == 3
    assert {case.metadata["independent_block"] for case in cases} == {
        "VR2-explicit"
    }


def test_procurement_cli_accepts_v2_config_and_data_root(tmp_path: Path) -> None:
    processor = _load_script("process_chilecompra_bulk.py")

    args = processor.parse_args([
        "--config", str(tmp_path / "config.yaml"),
        "--protocol", str(tmp_path / "protocol.json"),
        "--snapshot", str(tmp_path / "snapshot.jsonl.gz"),
        "--data-root", str(tmp_path / "data"),
    ])

    assert args.config == tmp_path / "config.yaml"
    assert args.protocol == tmp_path / "protocol.json"
    assert args.snapshot == tmp_path / "snapshot.jsonl.gz"
    assert args.data_root == tmp_path / "data"


def _contrast(
    contrast_id: str,
    *,
    effect: float,
    ci_low: float,
    ci_high: float,
    blocks: tuple[float, ...],
    track: str = "valuation",
    decision: str = "boundary",
) -> dict[str, object]:
    return {
        "contrast_id": contrast_id,
        "track": track,
        "effect": effect,
        "ci_low": ci_low,
        "ci_high": ci_high,
        "decision": decision,
        "independent_blocks": len(blocks),
        "block_effects": {
            f"{contrast_id}-block-{index}": value
            for index, value in enumerate(blocks, start=1)
        },
    }


def test_replication_analysis_keeps_waves_separate_and_classifies_direction() -> None:
    contrast_ids = (
        "V-BANZHAF-vs-SHAPLEY",
        "V-RVSV-vs-VSV",
        "P-CGLR-vs-GPS",
        "P-JTDEOM-vs-GPS",
        "T-MCAFEE-vs-TR",
        "T-SBBA-vs-TR",
    )
    v1 = (
        _contrast(contrast_ids[0], effect=0.20, ci_low=0.05, ci_high=0.30, blocks=(0.1, 0.3, 0.2)),
        _contrast(contrast_ids[1], effect=0.20, ci_low=0.10, ci_high=0.30, blocks=(0.1, 0.2, 0.3), decision="confirmed"),
        _contrast(contrast_ids[2], effect=0.00, ci_low=-0.05, ci_high=0.05, blocks=(0.0, 0.0, 0.0), track="procurement"),
        _contrast(contrast_ids[3], effect=0.00, ci_low=-0.05, ci_high=0.05, blocks=(0.0, 0.0, 0.0), track="procurement"),
        _contrast(contrast_ids[4], effect=-0.10, ci_low=-0.20, ci_high=-0.02, blocks=(-0.2, -0.1, 0.0), track="trading"),
        _contrast(contrast_ids[5], effect=0.10, ci_low=0.00, ci_high=0.20, blocks=(0.0, 0.1, 0.2), track="trading"),
    )
    v2 = (
        _contrast(contrast_ids[0], effect=0.10, ci_low=0.00, ci_high=0.20, blocks=(0.0, 0.2)),
        _contrast(contrast_ids[1], effect=-0.10, ci_low=-0.20, ci_high=-0.05, blocks=(-0.2, 0.0)),
        _contrast(contrast_ids[2], effect=0.00, ci_low=0.00, ci_high=0.00, blocks=(0.0, 0.0), track="procurement"),
        _contrast(contrast_ids[3], effect=0.20, ci_low=0.10, ci_high=0.30, blocks=(0.1, 0.3), track="procurement"),
        _contrast(contrast_ids[4], effect=-0.20, ci_low=-0.30, ci_high=-0.10, blocks=(-0.1, -0.3), track="trading"),
        _contrast(contrast_ids[5], effect=0.00, ci_low=0.00, ci_high=0.00, blocks=(0.0, 0.0), track="trading"),
    )

    report = analyze_replication_wave(v1, v2, minimum_v2_blocks=2)
    rows = {row.contrast_id: row for row in report.comparisons}

    assert report.errors == ()
    assert tuple(rows) == contrast_ids
    assert rows[contrast_ids[0]].direction_category == "same_sign"
    assert rows[contrast_ids[0]].interval_relation == "overlap"
    assert rows[contrast_ids[1]].direction_category == "sign_disagreement"
    assert rows[contrast_ids[1]].interval_relation == "disjoint"
    assert rows[contrast_ids[2]].direction_category == "both_zero"
    assert rows[contrast_ids[3]].direction_category == "emergent_nonzero"
    assert rows[contrast_ids[4]].direction_category == "same_sign"
    assert rows[contrast_ids[5]].direction_category == "attenuated_to_zero"
    assert {row.wave for row in report.block_effects} == {"v1", "v2"}
    assert len(report.block_effects) == 30
    assert all(row.v1_effect is not None and row.v2_effect is not None for row in rows.values())


def test_replication_analysis_fails_when_v2_has_fewer_than_two_blocks() -> None:
    v1 = (_contrast("only", effect=0.1, ci_low=0.0, ci_high=0.2, blocks=(0.0, 0.1, 0.2)),)
    v2 = (_contrast("only", effect=0.1, ci_low=0.1, ci_high=0.1, blocks=(0.1,)),)

    report = analyze_replication_wave(v1, v2, minimum_v2_blocks=2)

    assert report.errors == ("insufficient_v2_blocks:only:1<2",)
    assert report.comparisons[0].replication_verdict == "not_auditable"
