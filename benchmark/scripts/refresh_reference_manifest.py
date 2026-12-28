#!/usr/bin/env python3
"""Create or refresh the venue-neutral reference-core manifest."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from datamechbench.report import load_jsonl_results
from datamechbench.reproduction import _source_tree_digest, scientific_result_digest

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST = (
    REPOSITORY_ROOT / "benchmark" / "reproduction" / "reference_core_manifest.json"
)
SCIENTIFIC_RESULTS = "benchmark/reproduction/reference_run/raw_results.jsonl"
ARTIFACTS = {
    "LICENSE": "software_license",
    "benchmark/README.md": "benchmark_documentation",
    "benchmark/pyproject.toml": "benchmark_package",
    "benchmark/configs/reference_core.yaml": "reference_config",
    "benchmark/configs/extended_core.yaml": "extended_comparison_config",
    "benchmark/configs/privacy_security_evidence.yaml": "privacy_security_evidence_config",
    "benchmark/configs/heldout_confirmatory.yaml": "confirmatory_protocol_pointer",
    "benchmark/configs/heldout_replication.yaml": "replication_protocol_pointer",
    "benchmark/catalog/headline_suite.yaml": "headline_suite",
    "benchmark/catalog/benchmark_definition.yaml": "benchmark_task_contract",
    "benchmark/catalog/benchmark_release.yaml": "benchmark_release_contract",
    "benchmark/catalog/evaluation_budget.yaml": "evaluation_budget_contract",
    "benchmark/catalog/evaluation_ledger.yaml": "evaluation_selection_ledger",
    "benchmark/catalog/evidence_release.yaml": "evidence_release_contract",
    "benchmark/catalog/mechanisms.yaml": "mechanism_catalog",
    "benchmark/catalog/mechanism_risk_cards.yaml": "mechanism_risk_card_catalog",
    "benchmark/catalog/privacy_security_mechanisms.yaml": "privacy_security_admission_catalog",
    "benchmark/catalog/metrics.yaml": "metric_catalog",
    "benchmark/catalog/references.yaml": "reference_catalog",
    "benchmark/catalog/qualification.yaml": "qualification_policy",
    "benchmark/catalog/public_release.yaml": "public_release_contract",
    "benchmark/catalog/scaling_ladder.yaml": "resource_scaling_protocol",
    "benchmark/docs/core_contribution.md": "contribution_documentation",
    "benchmark/docs/benchmark_scope.md": "benchmark_scope",
    "benchmark/docs/evaluation_protocol.md": "evaluation_protocol",
    "benchmark/docs/governance_and_ethics.md": "governance_documentation",
    "benchmark/reproduction/README.md": "reproduction_documentation",
    "benchmark/reproduction/requirements-cpu.lock": "environment_lock",
    "benchmark/reproduction/scaling_audit.json": "resource_scaling_audit",
    "benchmark/reproduction/metamorphic_audit.json": "metamorphic_outcome_audit",
    "benchmark/reproduction/benchmark_overview.json": "generated_benchmark_overview",
    "benchmark/reproduction/benchmark_overview.md": "generated_benchmark_overview",
    "benchmark/scripts/build_scaling_contract.py": "resource_scaling_runner",
    "benchmark/scripts/build_reference_results.py": "reference_result_builder",
    "benchmark/scripts/check_reference_environment.py": "environment_preflight_entrypoint",
    "benchmark/scripts/reproduce_reference_core.py": "reproduction_entrypoint",
    "benchmark/scripts/run_metamorphic_audit.py": "metamorphic_audit_runner",
    "benchmark/scripts/build_reference_release_candidate.py": "release_builder",
    "benchmark/scripts/refresh_reference_manifest.py": "manifest_maintenance_entrypoint",
    "benchmark/submission_template/submission.yaml": "external_submission_template_metadata",
    "benchmark/submission_template/results.jsonl": "external_submission_template_results",
    "benchmark/case_submission_template/case_submission.yaml": "open_case_admission_template_metadata",
    "benchmark/case_submission_template/source_snapshot.json": "open_case_admission_template_source",
    "benchmark/case_submission_template/transform_case.py": "open_case_admission_template_transform",
    "benchmark/evidence/external_svarm_exact_shapley_v1.json": "external_implementation_validation_record",
    "benchmark/evidence/external_opendataval_knn_shapley_v1.json": "external_implementation_validation_record",
    "benchmark/evidence/external_erelsgl_mcafee_v1.json": "external_implementation_validation_record",
    "benchmark/evidence/external_erelsgl_trade_reduction_v1.json": "external_implementation_validation_record",
    "benchmark/evidence/external_erelsgl_sbba_v1.json": "external_implementation_validation_record",
    "benchmark/evidence/heldout_confirmatory_v1.json": "heldout_evidence_manifest",
    "benchmark/evidence/heldout_replication_v2.json": "heldout_evidence_manifest",
    "benchmark/evidence/heldout_protocol_v6.json": "heldout_protocol",
    "benchmark/evidence/heldout_replication_protocol_v1.json": "heldout_protocol",
    "benchmark/scripts/build_evidence_release.py": "heldout_evidence_runner",
    "benchmark/scripts/run_heldout_confirmation.py": "heldout_experiment_runner",
    "benchmark/scripts/check_evaluation_budget.py": "evaluation_budget_validator",
}
SOURCE_TREES = ("src/datavalor", "benchmark/src/datamechbench")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_manifest(repository_root: Path) -> dict[str, object]:
    results_path = repository_root / SCIENTIFIC_RESULTS
    if not results_path.is_file():
        raise FileNotFoundError(
            f"reference results are missing: {SCIENTIFIC_RESULTS}; "
            "run benchmark/scripts/build_reference_results.py"
        )
    results = load_jsonl_results(results_path)
    tracks = Counter(row.track for row in results)
    methods = {(row.track, row.method_id) for row in results}
    if set(tracks) != {"valuation", "procurement", "trading"}:
        raise ValueError(f"reference results do not cover all tracks: {dict(tracks)}")
    if len(methods) != 17:
        raise ValueError(f"reference results must cover 17 headline methods, got {len(methods)}")

    artifacts = []
    for relative, role in sorted(ARTIFACTS.items()):
        path = repository_root / relative
        if not path.is_file() or path.is_symlink():
            raise FileNotFoundError(f"required reference artifact is missing: {relative}")
        artifacts.append({"path": relative, "role": role, "sha256": _sha256(path)})

    source_trees = []
    for relative in SOURCE_TREES:
        path = repository_root / relative
        digest, count = _source_tree_digest(path)
        source_trees.append(
            {"path": relative, "sha256": digest, "file_count": count}
        )

    return {
        "schema_version": "1.0",
        "manifest_kind": "reference_core_reproduction",
        "release_id": "datamechbench-reference-v" + __import__("datamechbench").__version__ + "-code",
        "required_tracks": ["valuation", "procurement", "trading"],
        "scientific_results": {
            "path": SCIENTIFIC_RESULTS,
            "sha256": _sha256(results_path),
            "scientific_digest": scientific_result_digest(results),
            "row_count": len(results),
            "status_counts": dict(
                sorted(Counter(row.status for row in results).items())
            ),
            "track_counts": dict(sorted(tracks.items())),
        },
        "artifacts": artifacts,
        "source_trees": source_trees,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--repository-root", type=Path, default=REPOSITORY_ROOT)
    parser.add_argument("--release-id")
    args = parser.parse_args()
    root = args.repository_root.resolve()
    payload = build_manifest(root)
    if args.release_id:
        payload["release_id"] = args.release_id
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "manifest": args.manifest.as_posix(),
                "artifact_count": len(payload["artifacts"]),
                "row_count": payload["scientific_results"]["row_count"],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
