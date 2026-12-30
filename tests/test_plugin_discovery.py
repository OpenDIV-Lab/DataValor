import json
from importlib import metadata

import pytest

from datavalor import ComponentSpec, Registry, discover_plugins
from datavalor.cli import main
from datavalor.core import DuplicateComponentError, RegistryError, RegistryFrozenError
from datavalor.data_eval import MetricResult, QualityMetric, ScoreDirection
from datavalor.data_price import PricingMechanism, PricingModel
from datavalor.data_value import DataValuator


class Count(QualityMetric):
    spec = ComponentSpec("example.count", "1", "data_eval", "quality_metric")

    def compute(self, product, request, context):
        return MetricResult(
            self.spec.name,
            "size",
            request.scope,
            len(request.options["records"]),
            ScoreDirection.DESCRIPTIVE,
        )


class Value(DataValuator):
    @property
    def spec(self):
        return ComponentSpec("example.value", "1", "data_value", "valuator")

    def value(self, request, context):
        return 1


class Model(PricingModel):
    spec = ComponentSpec("example.model", "1", "data_price", "pricing_model")

    def quote(self, request, context):
        return 2


class Mechanism(PricingMechanism):
    spec = ComponentSpec("example.auction", "1", "data_price", "pricing_mechanism")

    def price(self, request, context):
        return 3


@pytest.fixture
def installed(tmp_path, monkeypatch):
    from datavalor import data_eval, data_price, data_value

    targets = [
        (data_eval, "QUALITY_METRICS", Count),
        (data_value, "VALUATORS", Value),
        (data_price, "PRICING_MODELS", Model),
        (data_price, "PRICING_MECHANISMS", Mechanism),
    ]
    dist = tmp_path / "sample_datavalor-1.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text("Name: sample-datavalor\nVersion: 1\n")
    entries = dist / "entry_points.txt"
    pairs = []
    lines = []
    for module, name, cls in targets:
        registry = Registry(getattr(module, name).namespace)
        monkeypatch.setattr(module, name, registry)
        pairs.append((registry, cls))
        lines.append(
            f"[datavalor.{registry.namespace}]\n{cls().spec.name} = {__name__}:{cls.__name__}\n"
        )
    entries.write_text("".join(lines))
    monkeypatch.setattr(
        metadata,
        "entry_points",
        lambda: metadata.EntryPoints(
            next(metadata.distributions(path=[str(tmp_path)])).entry_points
        ),
    )
    return pairs, entries


def test_discover_installed_components_twice(installed):
    pairs, _ = installed
    assert all(len(r) == 0 for r, _ in pairs)
    assert len(discover_plugins()) == 4
    assert discover_plugins() == ()
    for registry, cls in pairs:
        assert registry.names() == (cls().spec.name,)
        assert isinstance(registry.create(cls().spec.name), cls)


def test_cli_uses_installed_metric(installed, tmp_path):
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"uri": "data/examples/text.jsonl"}))
    output = tmp_path / "result.json"
    assert (
        main(
            [
                "evaluate",
                "--discover-plugins",
                "--metric",
                "example.count",
                "--config",
                str(config),
                "--output",
                str(output),
            ]
        )
        == 0
    )
    assert json.loads(output.read_text()) == {"name": "example.count", "value": 2, "statistics": {}}


def test_discovery_respects_frozen_registry(installed):
    pairs, _ = installed
    pairs[-1][0].freeze()
    with pytest.raises(RegistryFrozenError):
        discover_plugins()
    assert all(not r for r, _ in pairs)


def test_discovery_never_overwrites_existing_factory(installed):
    pairs, _ = installed
    registry = pairs[0][0]
    existing = Count()
    registry.register_instance(existing)
    with pytest.raises(DuplicateComponentError):
        discover_plugins()
    assert registry.create(existing.spec.name) is existing


@pytest.mark.parametrize(
    "target", [f"{__name__}:Model", "absent_dv_example:Missing", f"{__name__}:Count"]
)
def test_bad_entry_identifies_plugin(installed, target):
    pairs, entries = installed
    entries.write_text(f"[datavalor.data_eval.metrics]\nwrong.name = {target}\n")
    with pytest.raises(RegistryError, match="wrong.name"):
        discover_plugins()
    assert not pairs[0][0]


def test_duplicate_providers_leave_no_partial_registrations(installed):
    pairs, entries = installed
    with entries.open("a") as stream:
        stream.write(f"example.auction = {__name__}:Mechanism\n")
    with pytest.raises(DuplicateComponentError, match="example.auction"):
        discover_plugins()
    assert all(not r for r, _ in pairs)


def test_unrelated_groups_are_not_loaded(installed):
    pairs, entries = installed
    entries.write_text("[unrelated.plugins]\nmissing = absent_dv_example:Missing\n")
    assert discover_plugins() == ()
    assert all(not r for r, _ in pairs)
