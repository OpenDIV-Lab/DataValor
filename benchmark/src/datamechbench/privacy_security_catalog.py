"""Admission catalog for privacy-first and security-first mechanism boards."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

import yaml

from .resources import resource_path

DEFAULT_CATALOG = resource_path("catalog", "privacy_security_mechanisms.yaml")
ROLES = frozenset({"primary_method", "comparator"})
STATUSES = frozenset(
    {
        "executable_primary",
        "executable_comparator",
        "executable_algorithmic_core",
        "catalogued_requires_setting",
    }
)


@dataclass(frozen=True)
class PrivacySecurityPanel:
    panel_id: str
    board: str
    track: str
    setting: str
    metric_id: str
    direction: str
    interpretation: str
    minimum_ranked_methods: int = 2
    execution_status: str = "executable"
    frontier_axes: tuple[tuple[str, str], ...] = ()
    hard_constraints: tuple[tuple[str, str, float], ...] = ()


@dataclass(frozen=True)
class PrivacySecurityEntry:
    panel_id: str
    board: str
    method_id: str
    display_name: str
    role: str
    status: str
    primary_claim: str
    protected_object: str
    threat_model: str
    reference_keys: tuple[str, ...]
    implementation_fidelity: str
    required_work: str


@dataclass(frozen=True)
class PrivacySecurityCatalog:
    panels: Mapping[str, PrivacySecurityPanel]
    entries: tuple[PrivacySecurityEntry, ...]

    def entry(self, panel_id: str, method_id: str) -> PrivacySecurityEntry:
        for entry in self.entries:
            if entry.panel_id == panel_id and entry.method_id == method_id:
                return entry
        raise KeyError((panel_id, method_id))


def _required(item: Mapping[str, object], key: str, label: str) -> str:
    value = str(item.get(key, "")).strip()
    if not value:
        raise ValueError(f"{label} requires {key}")
    return value


def load_privacy_security_catalog(
    path: str | Path = DEFAULT_CATALOG,
) -> PrivacySecurityCatalog:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    panel_items = raw.get("panels", ())
    entry_items = raw.get("entries", ())
    if not isinstance(panel_items, list) or not isinstance(entry_items, list):
        raise ValueError("privacy/security panels and entries must be lists")

    panels: dict[str, PrivacySecurityPanel] = {}
    for item in panel_items:
        label = f"panel {item.get('panel_id', '<unknown>')}"
        panel_id = _required(item, "panel_id", label)
        if panel_id in panels:
            raise ValueError(f"duplicate privacy/security panel {panel_id}")
        board = _required(item, "board", label)
        direction = _required(item, "direction", label)
        if board not in {"privacy", "security"}:
            raise ValueError(f"{label} has unsupported board {board!r}")
        if direction not in {"maximize", "minimize"}:
            raise ValueError(f"{label} has unsupported direction {direction!r}")
        panels[panel_id] = PrivacySecurityPanel(
            panel_id=panel_id,
            board=board,
            track=_required(item, "track", label),
            setting=_required(item, "setting", label),
            metric_id=_required(item, "metric_id", label),
            direction=direction,
            interpretation=_required(item, "interpretation", label),
            minimum_ranked_methods=int(item.get("minimum_ranked_methods", 2)),
            execution_status=str(item.get("execution_status", "executable")),
            frontier_axes=tuple(
                (_required(axis, "metric_id", label), _required(axis, "direction", label))
                for axis in item.get("frontier_axes", ())
            ),
            hard_constraints=tuple(
                (
                    _required(constraint, "metric_id", label),
                    _required(constraint, "operator", label),
                    float(constraint["threshold"]),
                )
                for constraint in item.get("hard_constraints", ())
            ),
        )
        if panels[panel_id].minimum_ranked_methods < 2:
            raise ValueError(f"{label} requires at least two methods for a ranking")
        for metric_id, axis_direction in panels[panel_id].frontier_axes:
            if axis_direction not in {"maximize", "minimize"}:
                raise ValueError(f"{label} axis {metric_id} has unsupported direction")
        for metric_id, operator, _ in panels[panel_id].hard_constraints:
            if operator not in {"<=", ">="}:
                raise ValueError(f"{label} constraint {metric_id} has unsupported operator")

    entries: list[PrivacySecurityEntry] = []
    seen: set[tuple[str, str]] = set()
    for item in entry_items:
        panel_id = _required(item, "panel_id", "privacy/security entry")
        method_id = _required(item, "method_id", f"entry in {panel_id}")
        label = f"entry {panel_id}/{method_id}"
        if panel_id not in panels:
            raise ValueError(f"{label} references unknown panel")
        identity = (panel_id, method_id)
        if identity in seen:
            raise ValueError(f"duplicate privacy/security entry {identity}")
        seen.add(identity)
        role = _required(item, "role", label)
        status = _required(item, "status", label)
        if role not in ROLES:
            raise ValueError(f"{label} has unsupported role {role!r}")
        if status not in STATUSES:
            raise ValueError(f"{label} has unsupported status {status!r}")
        if status == "executable_primary" and role != "primary_method":
            raise ValueError(f"{label} executable_primary must be a primary_method")
        references = tuple(str(value) for value in item.get("reference_keys", ()))
        if not references:
            raise ValueError(f"{label} requires reference_keys")
        entries.append(
            PrivacySecurityEntry(
                panel_id=panel_id,
                board=panels[panel_id].board,
                method_id=method_id,
                display_name=_required(item, "display_name", label),
                role=role,
                status=status,
                primary_claim=_required(item, "primary_claim", label),
                protected_object=_required(item, "protected_object", label),
                threat_model=_required(item, "threat_model", label),
                reference_keys=references,
                implementation_fidelity=_required(item, "implementation_fidelity", label),
                required_work=_required(item, "required_work", label),
            )
        )
    return PrivacySecurityCatalog(panels=panels, entries=tuple(entries))


__all__ = [
    "DEFAULT_CATALOG",
    "PrivacySecurityCatalog",
    "PrivacySecurityEntry",
    "PrivacySecurityPanel",
    "load_privacy_security_catalog",
]
