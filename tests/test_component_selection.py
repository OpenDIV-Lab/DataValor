import json
from dataclasses import asdict

import pytest

from datavalor.core import ComponentQuery, ComponentSpec, Registry
from datavalor.data_eval import QUALITY_METRICS
from datavalor.data_price import PRICING_MECHANISMS, CombinatorialProcurementMechanism


def test_selection_is_lazy_ordered_and_compatible():
    registry = Registry("sample")

    def unexpected():
        pytest.fail("Selection must not construct components")

    for name in ("z", "a"):
        registry.register(ComponentSpec(name, "1", "sample", "metric"), unexpected)
    registry.freeze()
    assert registry.select(ComponentQuery()) == registry.specs()
    assert [s.name for s in registry.select(ComponentQuery())] == ["a", "z"]
    for query in (
        ComponentQuery(modality="text"),
        ComponentQuery(task_type="quality"),
        ComponentQuery(allowed_access=()),
        ComponentQuery(max_complexity="exponential"),
        ComponentQuery(scale=("rows", 1)),
    ):
        assert not registry.select(query)


def test_text_selection():
    query = ComponentQuery(
        modality="text", task_type="length", max_complexity="linear", allowed_access=("raw_text",)
    )
    (spec,) = QUALITY_METRICS.select(query)
    assert spec.name == "text.length_quality"
    assert QUALITY_METRICS.create(spec.name).spec == spec
    assert not ComponentQuery(modality="offers").matches(spec)
    assert not ComponentQuery(task_type="lexical").matches(spec)
    assert not ComponentQuery(max_complexity="constant").matches(spec)
    assert not ComponentQuery(allowed_access=()).matches(spec)
    assert ComponentQuery(allowed_access=()).matches(
        ComponentSpec("public", "1", "sample", "metric", privacy_requirements=())
    )


def test_exact_procurement_threshold_and_access():
    query = ComponentQuery(
        modality="offers",
        task_type="procurement",
        max_complexity="exponential",
        allowed_access=("buyer_values", "asks", "extra"),
        scale=("exact_asks", 20),
    )
    (spec,) = PRICING_MECHANISMS.select(query)
    assert spec.name == "combinatorial_procurement"
    assert not ComponentQuery(allowed_access=("asks",)).matches(spec)
    assert not ComponentQuery(scale=("rows", 1)).matches(spec)
    assert not ComponentQuery(scale=("exact_asks", 21)).matches(spec)
    small = CombinatorialProcurementMechanism(max_exact_asks=3).spec
    assert ComponentQuery(scale=("exact_asks", 3)).matches(small)
    assert not ComponentQuery(scale=("exact_asks", 4)).matches(small)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"scale": ("rows", -1)},
        {"scale": ("rows", True)},
        {"scale": ("rows",)},
        {"max_complexity": "fast"},
        {"allowed_access": "raw_text"},
        {"task_type": " "},
    ],
)
def test_invalid_constraints(kwargs):
    with pytest.raises(ValueError):
        ComponentQuery(**kwargs)


def test_invalid_declaration():
    with pytest.raises(ValueError):
        ComponentSpec("bad", "1", "sample", "metric", privacy_requirements=(" ",))


def test_selection_after_json_round_trip():
    spec = CombinatorialProcurementMechanism().spec
    restored = ComponentSpec(**json.loads(json.dumps(asdict(spec))))
    assert restored == spec
    assert ComponentQuery(scale=("exact_asks", 20)).matches(restored)
