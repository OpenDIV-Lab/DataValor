#!/usr/bin/env python3
"""Recompute old outcomes under old/new evaluators without rewriting either wave."""

import argparse
import importlib.util
import json
import sys
from collections import Counter
from dataclasses import asdict, replace
from pathlib import Path

from datamechbench.historical_replay import load_cases
from datamechbench.metrics import evaluate_procurement_metrics, evaluate_trading_metrics
from datamechbench.outcomes import parse_outcome
from datamechbench.qualification import summarize_constraint_profiles
from datamechbench.reference_evaluation import EXECUTION_DEPENDENT_METRIC_IDS
from datamechbench.report import load_jsonl_results, write_jsonl
from datamechbench.resource_artifacts import seal_artifacts
from datamechbench.runner import build_registry

p = argparse.ArgumentParser()
p.add_argument("--previous-metrics", type=Path, required=True)
a = p.parse_args()
root = Path(__file__).resolve().parents[1]
out = root / "outputs/evaluator_revision_v1"
out.mkdir(exist_ok=True)
spec = importlib.util.spec_from_file_location(
    "datamechbench._previous_metrics_rc3", a.previous_metrics
)
previous = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = previous
spec.loader.exec_module(previous)
registry = build_registry()
changes = []
summary = []
for wave in ["kdd_heldout_confirmatory", "kdd_heldout_replication_v2"]:
    source = root / "outputs" / wave
    rows = load_jsonl_results(source / "raw_results.jsonl")
    cases = load_cases(source / "case_snapshot")
    index = {(track, c.case_id): c for track, bank in cases.items() for c in bank}
    oracles = {}
    before = []
    after = []
    invalid = []
    market_count = 0
    for row in rows:
        if row.track != "valuation" and registry.create(row.method_id).spec.role == "oracle":
            oracles[(row.track, row.case_id)] = parse_outcome(row.track, row.outcome)
    for row in rows:
        if row.track == "valuation":
            before.append(row)
            after.append(row)
            continue
        market_count += 1
        case = index[(row.track, row.case_id)]
        method = registry.create(row.method_id)
        outcome = parse_outcome(row.track, row.outcome)
        oracle = oracles.get((row.track, row.case_id))
        old = getattr(previous, "evaluate_" + row.track + "_metrics")(
            case, outcome, method.spec, oracle, method=None, seed=row.seed
        )
        try:
            new = (
                {"procurement": evaluate_procurement_metrics, "trading": evaluate_trading_metrics}[
                    row.track
                ]
            )(case, outcome, method.spec, oracle, method=None, seed=row.seed)
        except Exception as e:
            invalid.append(dict(run_id=row.run_id, error=repr(e)))
            continue
        old_metrics = {
            **row.metrics,
            **{k: v.to_dict() for k, v in old.items() if k not in EXECUTION_DEPENDENT_METRIC_IDS},
        }
        new_metrics = {
            **row.metrics,
            **{k: v.to_dict() for k, v in new.items() if k not in EXECUTION_DEPENDENT_METRIC_IDS},
        }
        before.append(replace(row, metrics=old_metrics))
        after.append(
            replace(
                row, metrics=new_metrics, metadata={**row.metadata, "evaluator_version": "0.5.0rc1"}
            )
        )
        for metric in sorted(set(old) | set(new)):
            if metric in EXECUTION_DEPENDENT_METRIC_IDS:
                continue
            x = old[metric].to_dict()
            y = new[metric].to_dict()
            if x != y:
                changes.append(
                    dict(
                        wave=wave,
                        track=row.track,
                        method_id=row.method_id,
                        method_role=method.spec.role,
                        case_id=row.case_id,
                        seed=row.seed,
                        metric=metric,
                        before=x,
                        after=y,
                    )
                )

    def profiles(rr):
        return [asdict(x) for x in summarize_constraint_profiles(rr)]

    bp = profiles(before)
    ap = profiles(after)
    destination = out / wave
    destination.mkdir(exist_ok=True)
    write_jsonl(after, destination / "recomputed_results.jsonl")
    (destination / "qualification_before.json").write_text(json.dumps(bp, indent=2) + "\n")
    (destination / "qualification_after.json").write_text(json.dumps(ap, indent=2) + "\n")
    scientific = [
        "oracle_ratio",
        "realized_utility",
        "gain_from_trade_ratio",
        "realized_gain_from_trade",
        "trade_count",
    ]
    wc = [c for c in changes if c["wave"] == wave]
    summary.append(
        dict(
            wave=wave,
            rows=len(rows),
            market_rows=market_count,
            structurally_invalid=invalid,
            metric_field_changes=len(wc),
            changed_metric_counts=dict(Counter(c["metric"] for c in wc)),
            performance_values_changed=sum(c["metric"] in scientific for c in wc),
            qualification_profiles_equal=bp == ap,
            non_oracle_changed_rows=len(
                {
                    (c["case_id"], c["method_id"], c["seed"])
                    for c in wc
                    if c["method_role"] != "oracle"
                }
            ),
        )
    )
report = dict(
    version_before="0.4.0rc3",
    version_after="0.5.0rc1",
    waves=summary,
    structural_failures=sum(len(w["structurally_invalid"]) for w in summary),
    performance_values_changed=sum(w["performance_values_changed"] for w in summary),
    scope="Recomputes every saved market outcome under both metric implementations; preserves archived raw, historical evaluator and strategic observations. Counterfactual strategic metrics are not newly executed. Valuation is unchanged. Qualifications compare these corrected outcome metrics with saved strategic observations.",
    changes=changes,
)
(out / "summary.json").write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")
seal_artifacts(
    out,
    [
        Path(__file__),
        a.previous_metrics,
        root / "src/datamechbench/metrics.py",
        root / "src/datamechbench/market_contract.py",
    ],
)
print(json.dumps({k: v for k, v in report.items() if k != "changes"}, indent=2))
