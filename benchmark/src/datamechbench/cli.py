"""Command-line entry point for DataMechBench."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Sequence

from .case_submission import validate_case_submission
from .elr_analysis import analyze_elr_results
from .elr_evidence_report import write_elr_evidence_report
from .reference_evaluation import write_reference_outcome_audit
from .release import write_release_artifacts
from .report import (
    load_jsonl_results,
    write_jsonl,
    write_leaderboard_csvs,
    write_markdown_report,
    write_research_artifacts,
    write_track_csvs,
)
from .runner import build_cases, build_registry, load_config, run_benchmark
from .submission import evaluate_submission, validate_submission


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="datamechbench")
    from . import __version__

    parser.add_argument("--version", action="version", version="%(prog)s " + __version__)
    commands = parser.add_subparsers(dest="command", required=True)
    quickstart = commands.add_parser(
        "quickstart", help="train a small offline ML case and verify saved procurement outcomes"
    )
    quickstart.add_argument(
        "--output", required=True, help="empty output directory or existing result to verify"
    )
    quickstart.add_argument(
        "--verify", action="store_true", help="read-only outcome and scientific-digest replay"
    )
    resources = commands.add_parser(
        "verify-resources", help="replay saved external-resource studies"
    )
    for option in ("scale", "acquisition", "private-count", "fresh", "dam"):
        resources.add_argument("--" + option, type=Path, help="saved study directory")
    resources.add_argument(
        "--fast",
        action="store_true",
        help="skip selector and MILP re-execution; still replay saved outcomes",
    )
    historical = commands.add_parser(
        "verify-historical", help="recompute a frozen historical wave with its versioned evaluator"
    )
    historical.add_argument("--wave", type=Path, required=True)
    historical.add_argument(
        "--refit",
        action="store_true",
        help="refit utility models from the safe numerical case snapshot",
    )
    paper = commands.add_parser(
        "reproduce-paper", help="resource-bounded historical paper metric/model/mechanism execution"
    )
    paper.add_argument("--evidence-root", type=Path, required=True)
    paper.add_argument("--output", type=Path, required=True)
    paper.add_argument("--mode", choices=("metrics", "mechanisms", "full"), default="metrics")
    paper.add_argument("--max-seconds", type=float, default=300)
    paper.add_argument("--max-utility-calls", type=int, default=1000000)
    paper.add_argument("--finite-audit", action="store_true")
    feature = commands.add_parser(
        "verify-feature-market", help="recompute the feature-visible procurement study"
    )
    feature.add_argument("--study", type=Path, required=True)
    feature.add_argument("--refit", action="store_true")
    feature.add_argument("--source-root", type=Path)
    describe = commands.add_parser(
        "describe", help="render the public benchmark task and comparison contract"
    )
    describe.add_argument("--format", choices=("json", "markdown"), default="markdown")
    describe.add_argument("--output", help="optional output path")
    run = commands.add_parser("run", help="run a configured mechanism benchmark")
    run.add_argument("--config", required=True, help="YAML benchmark config")
    submission = commands.add_parser(
        "validate-submission", help="validate a result package without executing code"
    )
    submission.add_argument("--submission", required=True, help="submission directory")
    submission.add_argument(
        "--output",
        help="optional validation JSON path (defaults inside submission directory)",
    )
    evaluate = commands.add_parser(
        "evaluate-submission",
        help="validate raw outcomes and recompute authoritative metrics",
    )
    evaluate.add_argument("--submission", required=True, help="submission directory")
    evaluate.add_argument("--output", required=True, help="trusted evaluation JSON")
    case_submission = commands.add_parser(
        "validate-case-submission",
        help="validate an open-development case package without executing code",
    )
    case_submission.add_argument("--submission", required=True, help="case submission directory")
    case_submission.add_argument(
        "--output",
        help="optional validation JSON path (defaults inside submission directory)",
    )
    render = commands.add_parser(
        "render", help="regenerate reports from an existing raw_results.jsonl"
    )
    render.add_argument("--results", required=True, help="raw result JSONL")
    render.add_argument("--output", required=True, help="artifact output directory")
    render.add_argument("--config", help="optional original YAML run config")
    validate = commands.add_parser("validate", help="validate ELR raw-result invariants")
    validate.add_argument("--results", required=True, help="raw result JSONL")
    summarize = commands.add_parser("summarize", help="summarize ELR raw results")
    summarize.add_argument("--results", required=True, help="raw result JSONL")
    summarize.add_argument("--output", required=True, help="artifact output directory")
    summarize.add_argument("--bootstrap-samples", type=int, default=10_000)
    evidence = commands.add_parser(
        "evidence-report", help="generate the pre-registered ELR evidence report"
    )
    evidence.add_argument("--results", required=True, help="raw result JSONL")
    evidence.add_argument("--output", required=True, help="artifact output directory")
    evidence.add_argument("--bootstrap-samples", type=int, default=10_000)
    reference = commands.add_parser(
        "audit-reference-outcomes",
        help="recompute standard metrics from persisted reference outcomes",
    )
    reference.add_argument("--results", required=True, help="raw result JSONL")
    reference.add_argument("--output", required=True, help="audit JSON path")
    return parser


def _elr_declarations(results) -> tuple[tuple[str, ...], tuple[float, ...]]:
    primary = [row for row in results if row.metadata.get("primary_task", False)]
    cells = tuple(sorted({str(row.metadata.get("setting_id", row.case_id)) for row in primary}))
    budgets = tuple(sorted({float(row.metadata.get("budget", 0.0)) for row in primary}))
    return cells, budgets


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "verify-feature-market":
        from .feature_market_analysis import verify_feature_market

        report = verify_feature_market(args.study)
        if args.refit:
            if args.source_root is None:
                raise ValueError("--refit requires --source-root containing original public inputs")
            from .feature_reconstruction import reconstruct_feature_games

            report["reconstruction"] = reconstruct_feature_games(
                args.study, args.source_root, refit=True
            )
            report["valid"] = report["valid"] and report["reconstruction"]["valid"]
        print(json.dumps(report, indent=2))
        return 0 if report["valid"] else 1
    if args.command == "quickstart":
        from .quickstart import quickstart

        result = quickstart(Path(args.output), args.verify)
        print(json.dumps(result, sort_keys=True, indent=2))
        return 0 if result.get("valid", True) else 1
    if args.command == "reproduce-paper":
        from .paper_replay import run_paper_replay

        result = run_paper_replay(
            args.evidence_root,
            args.output,
            mode=args.mode,
            max_seconds=args.max_seconds,
            max_utility_calls=args.max_utility_calls,
            finite_audit=args.finite_audit,
        )
        print(json.dumps(result, sort_keys=True, indent=2))
        return 0 if result["valid"] else 1
    if args.command == "verify-historical":
        from .historical_replay import verify_historical

        result = verify_historical(args.wave, refit=args.refit)
        print(json.dumps(result, sort_keys=True, indent=2))
        return 0 if result["valid"] else 1
    if args.command == "verify-resources":
        from .resource_verification import (
            verify_acquisition,
            verify_dam,
            verify_fresh,
            verify_private_count,
            verify_scale,
        )

        checks = {}
        if args.scale:
            checks["scale"] = verify_scale(args.scale, not args.fast)
        if args.acquisition:
            checks["acquisition"] = verify_acquisition(args.acquisition, not args.fast)
        for name, function in (
            ("private_count", verify_private_count),
            ("fresh", verify_fresh),
            ("dam", verify_dam),
        ):
            if getattr(args, name):
                checks[name] = function(getattr(args, name))
        if not checks:
            raise ValueError("specify at least one saved study")
        print(
            json.dumps(
                {"verification_mode": "outcomes_only" if args.fast else "full", "studies": checks},
                sort_keys=True,
                indent=2,
            )
        )
        return 0 if all(result["valid"] for result in checks.values()) else 1
    if args.command == "describe":
        from .benchmark_definition import (
            load_benchmark_definition,
            validate_benchmark_definition,
        )
        from .benchmark_overview import build_overview, render_overview_markdown

        definition = load_benchmark_definition()
        registry = build_registry()
        cases = build_cases()
        validate_benchmark_definition(definition, registry, cases)
        overview = build_overview(definition, registry, cases)
        rendered = (
            json.dumps(overview, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
            if args.format == "json"
            else render_overview_markdown(overview)
        )
        if args.output:
            target = Path(args.output)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(rendered, encoding="utf-8")
        print(rendered, end="")
        return 0
    if args.command == "run":
        config = load_config(args.config)
        results = run_benchmark(config)
        output = Path(config.output_dir)
        write_jsonl(results, output / "raw_results.jsonl")
        write_track_csvs(results, output)
        write_leaderboard_csvs(results, output)
        write_research_artifacts(results, output, config_path=args.config)
        write_markdown_report(results, output / "report.md")
        write_release_artifacts(results, output, config_path=args.config)
        return 0
    if args.command == "validate-submission":
        validation = validate_submission(args.submission)
        payload = validation.to_dict()
        target = (
            Path(args.output)
            if args.output
            else Path(args.submission) / "submission_validation.json"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if validation.valid else 1
    if args.command == "evaluate-submission":
        payload = evaluate_submission(args.submission)
        target = Path(args.output)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if payload["validation"]["valid"] else 1
    if args.command == "validate-case-submission":
        validation = validate_case_submission(args.submission)
        payload = validation.to_dict()
        target = (
            Path(args.output)
            if args.output
            else Path(args.submission) / "case_submission_validation.json"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if validation.valid else 1
    if args.command == "render":
        results = load_jsonl_results(args.results)
        output = Path(args.output)
        write_track_csvs(results, output)
        write_leaderboard_csvs(results, output)
        write_research_artifacts(results, output, config_path=args.config)
        write_markdown_report(results, output / "report.md")
        write_release_artifacts(results, output, config_path=args.config)
        return 0
    if args.command == "audit-reference-outcomes":
        output = write_reference_outcome_audit(args.results, args.output, cases=build_cases())
        payload = json.loads(output.read_text(encoding="utf-8"))
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if payload["passed"] else 1
    if args.command == "validate":
        results = load_jsonl_results(args.results)
        run_ids = [row.run_id for row in results]
        cells, budgets = _elr_declarations(results)
        errors = []
        if len(run_ids) != len(set(run_ids)):
            errors.append("duplicate_run_ids")
        if not results:
            errors.append("empty_results")
        if not cells or not budgets:
            errors.append("missing_primary_declarations")
        payload = {
            "valid": not errors,
            "errors": errors,
            "result_count": len(results),
            "declared_cells": cells,
            "declared_budgets": budgets,
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0 if not errors else 1
    if args.command in {"summarize", "evidence-report"}:
        results = load_jsonl_results(args.results)
        cells, budgets = _elr_declarations(results)
        output = Path(args.output)
        output.mkdir(parents=True, exist_ok=True)
        if args.command == "summarize":
            analysis = analyze_elr_results(
                results,
                declared_cells=cells,
                declared_budgets=budgets,
                bootstrap_samples=args.bootstrap_samples,
            )
            (output / "elr_summary.json").write_text(
                json.dumps(analysis.to_dict(), indent=2, sort_keys=True) + "\n"
            )
        else:
            write_elr_evidence_report(
                results,
                output,
                declared_cells=cells,
                declared_budgets=budgets,
                bootstrap_samples=args.bootstrap_samples,
            )
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
