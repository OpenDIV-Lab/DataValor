"""Fail-closed parameter-selection and evaluation-budget contracts."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import yaml

from .benchmark_definition import BenchmarkDefinition, load_benchmark_definition
from .resources import resource_path


DEFAULT_EVALUATION_BUDGET = resource_path("catalog", "evaluation_budget.yaml")
DEFAULT_EVALUATION_LEDGER = resource_path("catalog", "evaluation_ledger.yaml")
TRACKS = ("valuation", "procurement", "trading")
REQUIRED_RESOURCES = frozenset(
    {"runtime_seconds", "peak_memory_bytes", "native_operation_count"}
)


@dataclass(frozen=True)
class SuiteBudget:
    suite_id: str
    method_source: str
    parameter_policy: str
    selection_data: str
    heldout_access: str
    seeds: tuple[int, ...]
    max_trials_per_method_setting: int
    selection_metric: str
    external_data_policy: str
    resource_reporting: tuple[str, ...]


@dataclass(frozen=True)
class EvaluationBudget:
    contract_id: str
    claim_boundary: str
    required_suites: tuple[str, ...]
    suites: Mapping[str, SuiteBudget]
    declared_method_counts: Mapping[str, Mapping[str, int]]


def _text(value: Any, label: str) -> str:
    result = str(value or "").strip()
    if not result:
        raise ValueError(f"{label} must be non-empty")
    return result


def load_evaluation_budget(
    path: str | Path = DEFAULT_EVALUATION_BUDGET,
) -> EvaluationBudget:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if raw.get("schema_version") != "1.0":
        raise ValueError("unsupported evaluation-budget schema_version")
    required = tuple(str(value) for value in raw.get("required_suites", ()))
    suites: dict[str, SuiteBudget] = {}
    for suite_id, item in (raw.get("suite_contracts") or {}).items():
        seed_policy = item.get("seed_policy") or {}
        if seed_policy.get("kind") != "fixed":
            raise ValueError(f"{suite_id} seed policy must be fixed")
        tuning = item.get("tuning_budget") or {}
        suites[str(suite_id)] = SuiteBudget(
            suite_id=str(suite_id),
            method_source=_text(item.get("method_source"), f"{suite_id}.method_source"),
            parameter_policy=_text(
                item.get("parameter_policy"), f"{suite_id}.parameter_policy"
            ),
            selection_data=_text(item.get("selection_data"), f"{suite_id}.selection_data"),
            heldout_access=_text(item.get("heldout_access"), f"{suite_id}.heldout_access"),
            seeds=tuple(int(value) for value in seed_policy.get("seeds", ())),
            max_trials_per_method_setting=int(
                tuning.get("max_trials_per_method_setting", -1)
            ),
            selection_metric=_text(
                tuning.get("selection_metric"), f"{suite_id}.selection_metric"
            ),
            external_data_policy=_text(
                item.get("external_data_policy"), f"{suite_id}.external_data_policy"
            ),
            resource_reporting=tuple(
                str(value) for value in item.get("resource_reporting", ())
            ),
        )
    tracks = {
        str(track): {str(suite): int(count) for suite, count in item.items()}
        for track, item in (raw.get("tracks") or {}).items()
    }
    return EvaluationBudget(
        contract_id=_text(raw.get("contract_id"), "contract_id"),
        claim_boundary=_text(raw.get("claim_boundary"), "claim_boundary"),
        required_suites=required,
        suites=suites,
        declared_method_counts=tracks,
    )


def validate_evaluation_budget(
    contract: EvaluationBudget,
    definition: BenchmarkDefinition | None = None,
) -> dict[str, Any]:
    benchmark = definition or load_benchmark_definition()
    errors: list[str] = []
    if tuple(contract.suites) != contract.required_suites:
        errors.append("suite contracts must exactly match required_suites in order")
    if tuple(contract.declared_method_counts) != TRACKS:
        errors.append("method counts must cover valuation, procurement, and trading")
    for suite_id in contract.required_suites:
        suite = contract.suites.get(suite_id)
        if suite is None:
            errors.append(f"missing suite: {suite_id}")
            continue
        if suite.heldout_access != "forbidden":
            errors.append(f"{suite_id}: held-out access must be forbidden during selection")
        if len(suite.seeds) < 3 or len(set(suite.seeds)) != len(suite.seeds):
            errors.append(f"{suite_id}: at least three unique fixed seeds are required")
        if suite.max_trials_per_method_setting < 0:
            errors.append(f"{suite_id}: tuning budget cannot be negative")
        if suite.external_data_policy != "declaration_required":
            errors.append(f"{suite_id}: external data must require declaration")
        missing_resources = REQUIRED_RESOURCES - set(suite.resource_reporting)
        if missing_resources:
            errors.append(
                f"{suite_id}: missing resource fields {sorted(missing_resources)}"
            )
        if suite_id == "reference" and (
            suite.selection_data != "none" or suite.max_trials_per_method_setting != 0
        ):
            errors.append("reference: frozen defaults permit neither selection data nor trials")
        if suite_id == "extended" and suite.selection_data != "development_only":
            errors.append("extended: selection data must be development_only")
        for track in TRACKS:
            task = benchmark.tasks[track]
            method_ids = getattr(task, suite.method_source, None)
            if method_ids is None:
                errors.append(f"{suite_id}: unknown method source {suite.method_source}")
                continue
            declared = contract.declared_method_counts.get(track, {}).get(suite_id)
            if declared != len(method_ids):
                errors.append(
                    f"{track}/{suite_id}: declared {declared}, definition has {len(method_ids)}"
                )
    if errors:
        raise ValueError("invalid evaluation budget: " + "; ".join(errors))
    return {
        "valid": True,
        "contract_id": contract.contract_id,
        "suite_count": len(contract.suites),
        "track_count": len(TRACKS),
        "declared_comparisons": sum(
            sum(item.values()) for item in contract.declared_method_counts.values()
        ),
    }


def validate_evaluation_ledger(
    ledger_path: str | Path = DEFAULT_EVALUATION_LEDGER,
    *,
    repository_root: str | Path | None = None,
    contract: EvaluationBudget | None = None,
    definition: BenchmarkDefinition | None = None,
) -> dict[str, Any]:
    """Validate observed selection declarations against configs and the budget."""

    from .runner import load_config

    source = Path(ledger_path)
    raw = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    if raw.get("schema_version") != "1.0":
        raise ValueError("unsupported evaluation-ledger schema_version")
    root = Path(repository_root).resolve() if repository_root else source.resolve().parents[2]
    budget = contract or load_evaluation_budget()
    benchmark = definition or load_benchmark_definition()
    suites = raw.get("suites") or {}
    errors: list[str] = []
    paper_ready = 0
    smoke_only = 0
    for suite_id in budget.required_suites:
        item = suites.get(suite_id)
        if not isinstance(item, Mapping):
            errors.append(f"missing ledger suite: {suite_id}")
            continue
        config_path = Path(str(item.get("config", "")))
        if config_path.is_absolute() or ".." in config_path.parts:
            errors.append(f"{suite_id}: config must be repository relative")
            continue
        try:
            config = load_config(root / config_path)
        except (OSError, ValueError) as exc:
            errors.append(f"{suite_id}: invalid config {type(exc).__name__}")
            continue
        suite = budget.suites[suite_id]
        role = str(item.get("evaluation_role", ""))
        if role not in {"smoke_verification", "paper_comparison"}:
            errors.append(f"{suite_id}: invalid evaluation_role")
        elif role == "paper_comparison":
            paper_ready += 1
            if tuple(config.seeds) != suite.seeds:
                errors.append(f"{suite_id}: config seeds drift from evaluation budget")
        else:
            smoke_only += 1
            if suite_id != "reference":
                errors.append(f"{suite_id}: only reference may be smoke_verification")
        if bool(item.get("heldout_accessed_during_selection")):
            errors.append(f"{suite_id}: held-out access was declared during selection")
        if str(item.get("selection_data", "")) != suite.selection_data:
            errors.append(f"{suite_id}: selection_data drifts from budget")
        trials = int(item.get("candidate_trials_per_method_setting", -1))
        if trials < 0 or trials > suite.max_trials_per_method_setting:
            errors.append(f"{suite_id}: candidate trials exceed budget")
        if not isinstance(item.get("external_data"), list):
            errors.append(f"{suite_id}: external_data declaration must be a list")
        for track in TRACKS:
            expected = getattr(benchmark.tasks[track], suite.method_source)
            observed = tuple(config.methods.get(track, {}))
            if observed != expected:
                errors.append(f"{suite_id}/{track}: configured methods drift from definition")
    if set(suites) != set(budget.required_suites):
        errors.append("ledger suites must exactly match the budget suites")
    if errors:
        raise ValueError("invalid evaluation ledger: " + "; ".join(errors))
    return {
        "valid": True,
        "ledger_id": str(raw.get("ledger_id", "")),
        "suite_count": len(suites),
        "paper_ready_suite_count": paper_ready,
        "smoke_only_suite_count": smoke_only,
    }


__all__ = [
    "DEFAULT_EVALUATION_BUDGET",
    "DEFAULT_EVALUATION_LEDGER",
    "EvaluationBudget",
    "SuiteBudget",
    "load_evaluation_budget",
    "validate_evaluation_budget",
    "validate_evaluation_ledger",
]
