"""Opt-in discovery of installed DataValor components."""

from __future__ import annotations

import inspect
from importlib import metadata

from .core import ComponentSpec, RegistryError
from .core.registry import _register_plugins


def _targets():
    # Import only on discovery so importing datavalor stays lightweight.
    from .data_eval import QUALITY_METRICS, QualityMetric
    from .data_price import PRICING_MECHANISMS, PRICING_MODELS, PricingMechanism, PricingModel
    from .data_value import VALUATORS, DataValuator

    return (
        (QUALITY_METRICS, QualityMetric, "quality_metric"),
        (VALUATORS, DataValuator, "valuator"),
        (PRICING_MODELS, PricingModel, "pricing_model"),
        (PRICING_MECHANISMS, PricingMechanism, "pricing_mechanism"),
    )


def _load(entry, interface, kind):
    try:
        cls = entry.load()
        if not inspect.isclass(cls) or not issubclass(cls, interface) or inspect.isabstract(cls):
            raise TypeError(f"expected a concrete {interface.__name__} subclass")
        inspect.signature(cls).bind()
        # Property-based specs follow the same convention as the built-in components.
        spec = cls().spec if isinstance(cls.spec, property) else cls.spec
        if not isinstance(spec, ComponentSpec):
            raise TypeError("expected a ComponentSpec")
        if spec.name != entry.name or spec.kind != kind:
            raise ValueError(f"expected name={entry.name!r}, kind={kind!r}")
        return spec, cls
    except Exception as exc:
        raise RegistryError(
            f"Cannot load {entry.group} entry {entry.name!r} ({entry.value}): {exc}"
        ) from exc


def discover_plugins() -> tuple[ComponentSpec, ...]:
    """Register trusted entry points and return only newly registered specs.

    Call during application startup before freezing registries. Importing a plugin
    executes its Python code. No third-party module is loaded by default.
    """
    entries = metadata.entry_points()
    pending = []
    for registry, interface, kind in _targets():
        group = f"datavalor.{registry.namespace}"
        for entry in sorted(entries.select(group=group), key=lambda ep: ep.name):
            spec, cls = _load(entry, interface, kind)
            pending.append((registry, spec, cls))

    return _register_plugins(pending)
