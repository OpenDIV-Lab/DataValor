"""Isolated worker; the parent enforces wall time and retains interruption status."""

from __future__ import annotations

import argparse
import hashlib
import json
import resource
import time
from dataclasses import asdict, replace
from pathlib import Path

import yaml

from .confirmatory import ContrastSpec, analyze_confirmatory_contrasts
from .historical_replay import load_cases, verify_historical
from .report import load_jsonl_results, write_jsonl
from .runner import BenchmarkConfig, build_registry, run_benchmark


class UtilityBudgetExceeded(RuntimeError):
    """A controlled interruption whose identity survives runner preparation."""

    def __init__(self, used, limit):
        super().__init__("mechanism utility budget exhausted")
        self.used = used
        self.limit = limit


class UtilityBudget:
    def __init__(self, limit):
        self.limit = limit
        self.used = 0
        self.exhausted = False

    def wrap(self, function):
        def utility(ids):
            if self.used >= self.limit:
                self.exhausted = True
                raise UtilityBudgetExceeded(self.used, self.limit)
            self.used += 1
            return function(ids)

        return utility


def science_outcome(value):
    if value is None:
        return None
    return {k: v for k, v in value.items() if k not in {"diagnostics"}}


def execute(evidence_root, output, mode, budget, finite_audit):
    from . import __version__

    source_files = [
        "paper_replay_worker.py",
        "historical_replay.py",
        "methods/procurement_truthful.py",
    ]
    source_hashes = {
        n: hashlib.sha256((Path(__file__).parent / n).read_bytes()).hexdigest()
        for n in source_files
    }
    summaries = []
    counter = UtilityBudget(budget)
    started = time.perf_counter()
    for name in ["kdd_heldout_confirmatory", "kdd_heldout_replication_v2"]:
        source = evidence_root / name
        if not source.is_dir():
            raise FileNotFoundError(source)
        destination = output / name
        destination.mkdir()
        config = yaml.safe_load((source / "source_config.yaml").read_text())
        old = load_jsonl_results(source / "raw_results.jsonl")
        snapshot_hash = hashlib.sha256(
            (source / "case_snapshot/snapshot_manifest.json").read_bytes()
        ).hexdigest()
        verification = verify_historical(source, refit=mode == "full")
        contrasts = [
            asdict(x)
            for x in analyze_confirmatory_contrasts(
                old,
                tuple(ContrastSpec(**s) for s in config["contrasts"]),
                decision_rule="legacy_interval",
            )
        ]
        expected = json.loads((source / "confirmatory_contrasts.json").read_text())
        contrast_match = json.loads(json.dumps(contrasts)) == expected
        result = dict(
            wave=name,
            mode=mode,
            snapshot_manifest_sha256=snapshot_hash,
            historical_verification=verification,
            contrasts_exactly_reproduced=contrast_match,
            mechanisms_executed=False,
            source_recollected=False,
        )
        if mode in {"mechanisms", "full"}:
            cases = load_cases(source / "case_snapshot", refit=mode == "full")
            cases = {
                track: tuple(
                    replace(c, utility=counter.wrap(c.utility))
                    if track == "valuation"
                    else replace(
                        c, public=replace(c.public, utility=counter.wrap(c.public.utility))
                    )
                    if track == "procurement"
                    else c
                    for c in bank
                )
                for track, bank in cases.items()
            }
            methods = {
                track: {m: {} for m in config["headline_methods"][track]}
                for track in config["headline_methods"]
            }
            # Persisted oracle rows belong to the execution inventory even when not in the headline list.
            for row in old:
                methods[row.track].setdefault(row.method_id, {})
            run = BenchmarkConfig(
                name="paper-replay-" + name,
                output_dir=str(destination),
                seeds=tuple(config["random_seeds"]),
                methods=methods,
                case_ids={track: tuple(c.case_id for c in bank) for track, bank in cases.items()},
                strategic_audit=False,
            )
            fresh = run_benchmark(run, cases=cases)
            write_jsonl(fresh, destination / "rerun_results.jsonl")

            def key(r):
                return (r.track, r.case_id, r.method_id, r.seed)

            previous = {key(r): r for r in old}
            current = {key(r): r for r in fresh}
            missing = sorted(set(previous) - set(current))
            extra = sorted(set(current) - set(previous))
            differences = []
            for k in set(previous) & set(current):
                if current[k].status != "completed" or science_outcome(
                    current[k].outcome
                ) != science_outcome(previous[k].outcome):
                    differences.append(
                        dict(
                            key=k,
                            status=current[k].status,
                            error=current[k].error,
                            stored=science_outcome(previous[k].outcome),
                            rerun=science_outcome(current[k].outcome),
                        )
                    )
            result.update(
                mechanisms_executed=True,
                mechanism_rows=len(fresh),
                mechanism_outcome_mismatches=differences,
                missing_rows=missing,
                extra_rows=extra,
                mechanism_utility_calls=counter.used,
                mechanism_utility_budget_exhausted=counter.exhausted,
                mechanism_match=not differences and not missing and not extra,
            )
        result["valid"] = (
            verification["valid"] and contrast_match and result.get("mechanism_match", True)
        )
        (destination / "verification.json").write_text(
            json.dumps(result, sort_keys=True, indent=2) + "\n"
        )
        summaries.append(result)
        print(name, "valid", result["valid"], "oracle_calls", counter.used, flush=True)
    finite = None
    if finite_audit:
        from .finite_incentives import run_finite_incentive_audit
        from .resources import resource_path

        configuration = yaml.safe_load(
            resource_path("catalog/finite_incentive_audit.yaml").read_text()
        )
        finite = run_finite_incentive_audit(configuration, build_registry())
        (output / "finite_report_audit.json").write_text(
            json.dumps(finite, sort_keys=True, indent=2) + "\n"
        )
    report = dict(
        package_version=__version__,
        source_sha256=source_hashes,
        valid=all(r["valid"] for r in summaries) and not counter.exhausted,
        waves=summaries,
        mode=mode,
        mechanism_utility_calls=counter.used,
        max_mechanism_utility_calls=budget,
        utility_budget_exhausted=counter.exhausted,
        elapsed_seconds=time.perf_counter() - started,
        peak_process_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        peak_memory_scope="Whole Linux worker ru_maxrss, not per-method Python allocation tracking",
        strategic_metric_reexecution=False,
        optional_finite_report_audit_executed=finite_audit,
        finite_audit_scope="Declared finite report domain; wall budget applies, mechanism utility counter does not instrument this separate audit."
        if finite_audit
        else None,
    )
    return report


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--evidence-root", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--mode", required=True)
    p.add_argument("--max-utility-calls", type=int, required=True)
    p.add_argument("--finite-audit", action="store_true")
    a = p.parse_args()
    try:
        r = execute(a.evidence_root, a.output, a.mode, a.max_utility_calls, a.finite_audit)
    except UtilityBudgetExceeded as exc:
        from . import __version__

        r = dict(
            valid=False,
            package_version=__version__,
            mode=a.mode,
            utility_budget_exhausted=True,
            mechanism_utility_calls=exc.used,
            max_mechanism_utility_calls=exc.limit,
            status="utility_budget_exhausted",
            error=str(exc),
            incomplete=True,
            completed_wave_reports=[
                str(p.relative_to(a.output)) for p in sorted(a.output.glob("*/verification.json"))
            ],
            scope="Interrupted during mechanism/oracle preparation or execution. Partial files retained; no missing wave is treated as reproduced.",
        )
    (a.output / "worker_report.json").write_text(json.dumps(r, sort_keys=True, indent=2) + "\n")
    return 0 if r["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
