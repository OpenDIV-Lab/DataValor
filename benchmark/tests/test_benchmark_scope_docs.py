import json
from pathlib import Path

from datamechbench.benchmark_definition import (
    load_benchmark_definition,
    validate_benchmark_definition,
)
from datamechbench.benchmark_overview import build_overview, render_overview_markdown
from datamechbench.runner import build_cases, build_registry


ROOT = Path(__file__).resolve().parents[1]


def _expected_overview():
    definition = load_benchmark_definition()
    registry = build_registry()
    cases = build_cases()
    validate_benchmark_definition(definition, registry, cases)
    return build_overview(definition, registry, cases)


def test_tracked_overview_artifacts_are_generated_from_the_public_contract():
    overview = _expected_overview()
    json_path = ROOT / "reproduction" / "benchmark_overview.json"
    markdown_path = ROOT / "reproduction" / "benchmark_overview.md"

    assert json.loads(json_path.read_text(encoding="utf-8")) == overview
    assert markdown_path.read_text(encoding="utf-8") == render_overview_markdown(overview)


def test_default_docs_lead_with_one_novelty_and_complete_scope():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    core = (ROOT / "docs" / "core_contribution.md").read_text(encoding="utf-8")
    scope = (ROOT / "docs" / "benchmark_scope.md").read_text(encoding="utf-8")

    assert "完整机制" in readme[:1800]
    assert "17 / 14 / 13" in readme
    assert "catalog/benchmark_definition.yaml" in readme
    assert "datamechbench describe" in readme

    assert "## 唯一中心命题" in core
    assert "## 三项核心技术贡献" in core
    assert "Supporting validation" in core
    assert "十一个" not in core

    for phrase in (
        "数据贡献估值",
        "预算约束数据采购",
        "双边数据交易",
        "决策性能",
        "经济约束",
        "结构响应",
        "来源与实现保真度",
    ):
        assert phrase in scope


def test_default_document_route_is_venue_neutral_and_points_to_scope_contract():
    index = (ROOT / "docs" / "README.md").read_text(encoding="utf-8")

    assert "kdd_heldout_findings" not in index.lower()
    assert "benchmark_scope.md" in index
    assert "benchmark_definition.yaml" in index

