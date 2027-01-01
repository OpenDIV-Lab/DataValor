"""Common component metadata and extension protocol."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

_COSTS = (
    "constant",
    "logarithmic",
    "linear",
    "linearithmic",
    "quadratic",
    "cubic",
    "exponential",
    "factorial",
)


def _validate_tags(tags: tuple[str, ...]) -> None:
    if not isinstance(tags, tuple) or any(not isinstance(t, str) or not t.strip() for t in tags):
        raise ValueError("Expected a tuple of non-empty tags")


def _validate_limits(complexity: str | None, scale: tuple[str, int] | None) -> None:
    if complexity is not None and complexity not in _COSTS:
        raise ValueError(f"Unknown complexity {complexity!r}, choose from {_COSTS}")
    if scale is not None:
        if not isinstance(scale, tuple) or len(scale) != 2:
            raise ValueError("Expected scale as (unit, count)")
        unit, count = scale
        _validate_tags((unit,))
        if type(count) is not int or count < 0:
            raise ValueError("Scale count must be a non-negative integer")


@dataclass(frozen=True)
class ComponentSpec:
    """Stable metadata used for discovery, provenance, and capability checks."""

    name: str
    version: str
    module: str
    kind: str
    api_version: str = "datavalor.component/v1alpha1"
    capabilities: tuple[str, ...] = ()
    requires: tuple[str, ...] = ()
    description: str = ""
    modalities: tuple[str, ...] = ()
    task_types: tuple[str, ...] = ()
    complexity: str | None = None
    privacy_requirements: tuple[str, ...] | None = None
    scale_limit: tuple[str, int] | None = None

    def __post_init__(self) -> None:
        # JSON artifact readers supply arrays for tuple fields.
        for field in (
            "capabilities",
            "requires",
            "modalities",
            "task_types",
            "privacy_requirements",
            "scale_limit",
        ):
            value = getattr(self, field)
            if isinstance(value, list):
                object.__setattr__(self, field, tuple(value))
        _validate_tags(self.modalities)
        _validate_tags(self.task_types)
        if self.privacy_requirements is not None:
            _validate_tags(self.privacy_requirements)
        _validate_limits(self.complexity, self.scale_limit)


@dataclass(frozen=True)
class ComponentQuery:
    """Constraints applied together. Missing declarations fail active filters."""

    modality: str | None = None
    task_type: str | None = None
    max_complexity: str | None = None
    allowed_access: tuple[str, ...] | None = None
    scale: tuple[str, int] | None = None

    def __post_init__(self) -> None:
        _validate_tags(tuple(t for t in (self.modality, self.task_type) if t is not None))
        if self.allowed_access is not None:
            _validate_tags(self.allowed_access)
        _validate_limits(self.max_complexity, self.scale)

    def matches(self, spec: ComponentSpec) -> bool:
        if self.modality is not None and self.modality not in spec.modalities:
            return False
        if self.task_type is not None and self.task_type not in spec.task_types:
            return False
        if self.max_complexity is not None:
            if spec.complexity is None or _COSTS.index(spec.complexity) > _COSTS.index(
                self.max_complexity
            ):
                return False
        if self.allowed_access is not None:
            if spec.privacy_requirements is None or not set(spec.privacy_requirements).issubset(
                self.allowed_access
            ):
                return False
        if self.scale is not None:
            unit, count = self.scale
            if (
                spec.scale_limit is None
                or spec.scale_limit[0] != unit
                or spec.scale_limit[1] < count
            ):
                return False
        return True


@runtime_checkable
class Component(Protocol):
    """Structural protocol implemented by every registered component."""

    @property
    def spec(self) -> ComponentSpec:
        """Return immutable component metadata."""


class BaseComponent(ABC):
    """Nominal base class for built-in and class-based extension interfaces."""

    @property
    @abstractmethod
    def spec(self) -> ComponentSpec:
        """Return immutable component metadata."""
