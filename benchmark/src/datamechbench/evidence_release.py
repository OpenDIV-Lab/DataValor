"""Versioned paths and fail-closed validation for benchmark evidence waves."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from .resources import resource_path


DEFAULT_EVIDENCE_RELEASE = resource_path("catalog", "evidence_release.yaml")


@dataclass(frozen=True)
class EvidenceWave:
    wave_id: str
    config: Path
    protocol: Path
    evidence_manifest: Path
    results: Path
    build_command: str


@dataclass(frozen=True)
class EvidenceRelease:
    release_id: str
    claim_boundary: str
    repository_root: Path
    waves: Mapping[str, EvidenceWave]


@dataclass(frozen=True)
class EvidenceReleaseValidation:
    valid: bool
    checked_waves: tuple[str, ...]
    missing_source_files: tuple[str, ...]
    missing_results: tuple[str, ...]
    rebuild_commands: tuple[str, ...]


def _nonempty(value: Any, label: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{label} must be non-empty")
    return text


def _default_root(catalog_path: Path) -> Path:
    if catalog_path.parent.name == "catalog":
        return catalog_path.parent.parent
    return Path.cwd()


def _resolve(root: Path, value: Any, label: str) -> Path:
    raw = Path(_nonempty(value, label))
    if raw.is_absolute() or ".." in raw.parts:
        raise ValueError(f"{label} must stay inside the evidence-release root")
    candidate = root.resolve() / raw
    resolved = candidate.resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError as exc:
        raise ValueError(f"{label} escapes the evidence-release root") from exc
    return candidate


def _manifest_relative_path(value: Any) -> Path:
    path = Path(_nonempty(value, "manifest path"))
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("manifest path must be repository relative")
    parts = path.parts[1:] if path.parts and path.parts[0] == "benchmark" else path.parts
    return Path(*parts)


def load_evidence_release(
    path: str | Path = DEFAULT_EVIDENCE_RELEASE,
    *,
    repository_root: str | Path | None = None,
) -> EvidenceRelease:
    source = Path(path).resolve()
    raw = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    if raw.get("schema_version") != "1.0":
        raise ValueError("unsupported evidence-release schema_version")
    wave_items = raw.get("waves")
    if not isinstance(wave_items, Mapping) or not wave_items:
        raise ValueError("evidence release must define at least one wave")
    root = (
        Path(repository_root).resolve()
        if repository_root is not None
        else _default_root(source).resolve()
    )
    waves: dict[str, EvidenceWave] = {}
    for raw_wave_id, item in wave_items.items():
        wave_id = _nonempty(raw_wave_id, "wave_id")
        if not isinstance(item, Mapping):
            raise ValueError(f"waves.{wave_id} must be a mapping")
        waves[wave_id] = EvidenceWave(
            wave_id=wave_id,
            config=_resolve(root, item.get("config"), f"waves.{wave_id}.config"),
            protocol=_resolve(root, item.get("protocol"), f"waves.{wave_id}.protocol"),
            evidence_manifest=_resolve(
                root,
                item.get("evidence_manifest"),
                f"waves.{wave_id}.evidence_manifest",
            ),
            results=_resolve(root, item.get("results"), f"waves.{wave_id}.results"),
            build_command=_nonempty(
                item.get("build_command"), f"waves.{wave_id}.build_command"
            ),
        )
    return EvidenceRelease(
        release_id=_nonempty(raw.get("release_id"), "release_id"),
        claim_boundary=_nonempty(raw.get("claim_boundary", "not declared"), "claim_boundary"),
        repository_root=root,
        waves=waves,
    )


def validate_evidence_release(
    release: EvidenceRelease,
    *,
    waves: Sequence[str] | None = None,
    require_results: bool = False,
) -> EvidenceReleaseValidation:
    selected = tuple(waves or release.waves)
    unknown = sorted(set(selected) - set(release.waves))
    if unknown:
        raise ValueError(f"unknown evidence waves: {unknown}")
    missing_source_files: list[str] = []
    missing_results: list[str] = []
    rebuild_commands: list[str] = []
    for wave_id in selected:
        wave = release.waves[wave_id]
        for label, path in (
            ("config", wave.config),
            ("protocol", wave.protocol),
            ("evidence_manifest", wave.evidence_manifest),
        ):
            if not path.is_file():
                missing_source_files.append(f"{wave_id}:{label}:{path}")
            elif path.is_symlink():
                missing_source_files.append(f"{wave_id}:{label}_symlink:{path}")
        if wave.protocol.is_file() and wave.evidence_manifest.is_file():
            try:
                manifest = json.loads(wave.evidence_manifest.read_text(encoding="utf-8"))
                expected = str((manifest.get("protocol") or {}).get("sha256", ""))
                observed = hashlib.sha256(wave.protocol.read_bytes()).hexdigest()
            except (OSError, json.JSONDecodeError, AttributeError) as exc:
                missing_source_files.append(
                    f"{wave_id}:invalid_evidence_manifest:{type(exc).__name__}"
                )
            else:
                if not expected or observed != expected:
                    missing_source_files.append(
                        f"{wave_id}:protocol_sha256:{wave.protocol}"
                    )
        if not wave.results.is_file():
            missing_results.append(wave_id)
            rebuild_commands.append(wave.build_command)
        elif wave.results.is_symlink():
            missing_source_files.append(f"{wave_id}:results_symlink:{wave.results}")
        else:
            try:
                manifest = json.loads(wave.evidence_manifest.read_text(encoding="utf-8"))
                result_record = manifest.get("results") or {}
                declared_path = _manifest_relative_path(result_record.get("path"))
                expected_path = wave.results.relative_to(release.repository_root)
                expected_hash = _nonempty(result_record.get("sha256"), "results.sha256")
                observed_hash = hashlib.sha256(wave.results.read_bytes()).hexdigest()
            except (OSError, json.JSONDecodeError, AttributeError, ValueError) as exc:
                missing_source_files.append(
                    f"{wave_id}:invalid_result_binding:{type(exc).__name__}"
                )
            else:
                if declared_path != expected_path:
                    missing_source_files.append(
                        f"{wave_id}:result_path_binding:{declared_path}!={expected_path}"
                    )
                if observed_hash != expected_hash:
                    missing_source_files.append(
                        f"{wave_id}:result_sha256:{wave.results}"
                    )
    return EvidenceReleaseValidation(
        valid=not missing_source_files and (not require_results or not missing_results),
        checked_waves=selected,
        missing_source_files=tuple(missing_source_files),
        missing_results=tuple(missing_results),
        rebuild_commands=tuple(rebuild_commands),
    )


def require_evidence_release(
    release: EvidenceRelease,
    *,
    waves: Sequence[str] | None = None,
) -> EvidenceReleaseValidation:
    report = validate_evidence_release(
        release, waves=waves, require_results=True
    )
    if report.valid:
        return report
    details = []
    if report.missing_source_files:
        details.append("missing source contracts: " + "; ".join(report.missing_source_files))
    if report.missing_results:
        details.append("missing result waves: " + ", ".join(report.missing_results))
        details.append("rebuild with: " + " | ".join(report.rebuild_commands))
    raise FileNotFoundError("evidence release is incomplete; " + "; ".join(details))


__all__ = [
    "DEFAULT_EVIDENCE_RELEASE",
    "EvidenceRelease",
    "EvidenceReleaseValidation",
    "EvidenceWave",
    "load_evidence_release",
    "require_evidence_release",
    "validate_evidence_release",
]
