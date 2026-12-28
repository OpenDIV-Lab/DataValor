import json

from datamechbench.benchmark_definition import (
    load_benchmark_definition,
    validate_benchmark_definition,
)
from datamechbench.benchmark_overview import (
    build_overview,
    metric_eligibility,
    render_overview_markdown,
)
from datamechbench.cli import main
from datamechbench.runner import build_cases, build_registry


def _overview():
    definition = load_benchmark_definition()
    registry = build_registry()
    cases = build_cases()
    validate_benchmark_definition(definition, registry, cases)
    return build_overview(definition, registry, cases)


def test_overview_reports_complete_tiers_roles_and_setting_coverage():
    overview = _overview()

    assert overview["summary"] == {
        "task_count": 3,
        "evaluation_dimension_count": 8,
        "reference_method_count": 17,
        "extended_method_count": 44,
        "representative_setting_count": 10,
    }
    assert overview["tracks"]["valuation"]["method_counts"] == {
        "reference": 6,
        "extended": 17,
        "method": 16,
        "baseline": 0,
        "oracle": 1,
    }
    assert overview["tracks"]["trading"]["method_counts"] == {
        "reference": 5,
        "extended": 13,
        "method": 10,
        "baseline": 2,
        "oracle": 1,
    }
    for track in overview["tracks"].values():
        for setting in track["settings"]:
            minimum = 6 if setting["setting_id"] == "V-UTILITY-NOISE" else 10
            assert setting["primary_eligible_method_count"] >= minimum


def test_metric_eligibility_is_conjunctive_and_explains_missing_inputs():
    definition = load_benchmark_definition()
    registry = build_registry()
    trading = definition.tasks["trading"]
    specs = {spec.method_id: spec for spec in registry.specs("trading")}
    gft = next(item for item in trading.primary_metrics if item.metric_id == "gain_from_trade_ratio")
    wbb = next(item for item in trading.guardrail_metrics if item.metric_id == "weak_budget_balance")

    assert metric_eligibility(specs["efficient_clearing"], gft, trading.evaluator_evidence) == {
        "status": "eligible",
        "missing_capabilities": [],
        "missing_evidence": [],
    }
    assert metric_eligibility(specs["efficient_clearing"], wbb, trading.evaluator_evidence) == {
        "status": "ineligible",
        "missing_capabilities": ["payments"],
        "missing_evidence": [],
    }
    assert metric_eligibility(specs["mcafee"], wbb, trading.evaluator_evidence)["status"] == "eligible"


def test_setting_specific_evidence_prevents_spurious_metric_eligibility():
    overview = _overview()
    settings = {
        item["setting_id"]: item
        for item in overview["tracks"]["valuation"]["settings"]
    }

    contribution = settings["V-CONTRIBUTION"]["metric_eligibility"]["corruption_auroc"]
    corruption = settings["V-CORRUPTION"]["metric_eligibility"]["corruption_auroc"]
    assert contribution["eligible_method_count"] == 0
    assert contribution["reason_counts"] == {"missing_evidence:corruption_labels": 17}
    assert corruption["eligible_method_count"] == 17


def test_overview_renderers_are_deterministic_and_share_the_same_facts():
    overview = _overview()
    markdown = render_overview_markdown(overview)

    assert markdown == render_overview_markdown(overview)
    assert "# DataMechBench benchmark overview" in markdown
    assert "| valuation | 6 | 17 | 4 |" in markdown
    assert "No cross-track composite ranking" in markdown
    assert json.loads(json.dumps(overview, sort_keys=True))["benchmark_id"] == overview["benchmark_id"]


def test_describe_cli_writes_json_and_markdown_from_the_public_contract(tmp_path, capsys):
    json_path = tmp_path / "overview.json"
    markdown_path = tmp_path / "overview.md"

    assert main(["describe", "--format", "json", "--output", str(json_path)]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed == json.loads(json_path.read_text(encoding="utf-8"))

    assert main(["describe", "--format", "markdown", "--output", str(markdown_path)]) == 0
    assert capsys.readouterr().out == markdown_path.read_text(encoding="utf-8")

