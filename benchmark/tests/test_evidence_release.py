from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest
import yaml

from datamechbench.evidence_release import (
    load_evidence_release,
    require_evidence_release,
    validate_evidence_release,
)


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def _catalog(tmp_path: Path) -> Path:
    (tmp_path / "config.yaml").write_text("schema_version: '1.0'\n", encoding="utf-8")
    (tmp_path / "protocol.json").write_text("{}\n", encoding="utf-8")
    protocol_sha = hashlib.sha256((tmp_path / "protocol.json").read_bytes()).hexdigest()
    (tmp_path / "evidence.json").write_text(
        '{"protocol":{"sha256":"' + protocol_sha + '"}}\n', encoding="utf-8"
    )
    source = tmp_path / "release.yaml"
    source.write_text(
        yaml.safe_dump(
            {
                "schema_version": "1.0",
                "release_id": "test-evidence-v1",
                "waves": {
                    "heldout_v1": {
                        "config": "config.yaml",
                        "protocol": "protocol.json",
                        "evidence_manifest": "evidence.json",
                        "results": "outputs/v1/raw_results.jsonl",
                        "build_command": "datamechbench-evidence build --wave heldout_v1",
                    }
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return source


def test_source_contract_can_validate_without_generated_results(tmp_path: Path) -> None:
    contract = load_evidence_release(_catalog(tmp_path), repository_root=tmp_path)

    report = validate_evidence_release(contract, require_results=False)

    assert report.valid
    assert report.missing_results == ("heldout_v1",)
    assert report.missing_source_files == ()


def test_missing_results_fail_early_with_exact_rebuild_command(tmp_path: Path) -> None:
    contract = load_evidence_release(_catalog(tmp_path), repository_root=tmp_path)

    with pytest.raises(FileNotFoundError, match="datamechbench-evidence build --wave heldout_v1"):
        require_evidence_release(contract, waves=("heldout_v1",))


def test_runtime_sources_have_no_stale_venue_specific_evidence_paths() -> None:
    stale = (
        "benchmark/outputs/kdd_heldout",
        "benchmark/evidence/kdd_heldout",
        "benchmark/configs/kdd_heldout",
    )
    roots = (
        REPOSITORY_ROOT / "benchmark" / "src",
        REPOSITORY_ROOT / "benchmark" / "scripts",
    )
    violations = []
    for root in roots:
        for path in root.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            violations.extend(
                f"{path.relative_to(REPOSITORY_ROOT)}:{token}"
                for token in stale
                if token in text
            )

    assert violations == []


def test_released_source_contract_is_complete_without_generated_results() -> None:
    release = load_evidence_release()
    report = validate_evidence_release(release, require_results=False)

    assert report.valid is True
    assert report.missing_source_files == ()
    # Generated outcomes are intentionally distributed or rebuilt separately.
    assert report.missing_results == ("heldout_v1", "replication_v2")
    assert all("build_evidence_release.py" in command for command in report.rebuild_commands)


def test_source_contract_resolves_from_relocated_package_tree(tmp_path: Path) -> None:
    package = tmp_path / "share" / "datamechbench"
    for directory in ("catalog", "configs", "evidence"):
        (package / directory).mkdir(parents=True, exist_ok=True)
    shutil.copy2(
        REPOSITORY_ROOT / "benchmark" / "catalog" / "evidence_release.yaml",
        package / "catalog" / "evidence_release.yaml",
    )
    for name in ("heldout_confirmatory.yaml", "heldout_replication.yaml"):
        shutil.copy2(REPOSITORY_ROOT / "benchmark" / "configs" / name, package / "configs" / name)
    for name in (
        "heldout_confirmatory_v1.json",
        "heldout_replication_v2.json",
        "heldout_protocol_v6.json",
        "heldout_replication_protocol_v1.json",
    ):
        shutil.copy2(REPOSITORY_ROOT / "benchmark" / "evidence" / name, package / "evidence" / name)

    release = load_evidence_release(package / "catalog" / "evidence_release.yaml")
    report = validate_evidence_release(release, require_results=False)

    assert release.repository_root == package.resolve()
    assert report.valid is True


def test_source_contract_rejects_protocol_hash_drift(tmp_path: Path) -> None:
    contract = load_evidence_release(_catalog(tmp_path), repository_root=tmp_path)
    (tmp_path / "protocol.json").write_text('{"tampered":true}\n', encoding="utf-8")

    report = validate_evidence_release(contract, require_results=False)

    assert report.valid is False
    assert any("protocol_sha256" in item for item in report.missing_source_files)


def test_result_binding_rejects_tampered_generated_outcome(tmp_path: Path) -> None:
    contract = load_evidence_release(_catalog(tmp_path), repository_root=tmp_path)
    wave = contract.waves["heldout_v1"]
    wave.results.parent.mkdir(parents=True)
    wave.results.write_text('{"status":"completed"}\n', encoding="utf-8")
    payload = json.loads(wave.evidence_manifest.read_text(encoding="utf-8"))
    payload["results"] = {
        "path": "outputs/v1/raw_results.jsonl",
        "sha256": hashlib.sha256(wave.results.read_bytes()).hexdigest(),
    }
    wave.evidence_manifest.write_text(json.dumps(payload), encoding="utf-8")
    assert validate_evidence_release(contract, require_results=True).valid is True

    wave.results.write_text('{"status":"tampered"}\n', encoding="utf-8")
    report = validate_evidence_release(contract, require_results=True)

    assert report.valid is False
    assert any("result_sha256" in item for item in report.missing_source_files)


def test_release_rejects_absolute_and_parent_paths(tmp_path: Path) -> None:
    source = _catalog(tmp_path)
    payload = yaml.safe_load(source.read_text(encoding="utf-8"))
    payload["waves"]["heldout_v1"]["config"] = "/tmp/outside.yaml"
    source.write_text(yaml.safe_dump(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="inside the evidence-release root"):
        load_evidence_release(source, repository_root=tmp_path)
