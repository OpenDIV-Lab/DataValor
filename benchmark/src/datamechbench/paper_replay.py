"""Resource-bounded paper execution from versioned, safe numerical snapshots."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path


def run_paper_replay(
    evidence_root: Path,
    output: Path,
    *,
    mode="metrics",
    max_seconds=300,
    max_utility_calls=1000000,
    finite_audit=False,
):
    if mode not in {"metrics", "mechanisms", "full"}:
        raise ValueError("unknown execution mode")
    if max_seconds <= 0 or max_utility_calls <= 0:
        raise ValueError("positive resource budgets required")
    if output.exists() and any(output.iterdir()):
        raise ValueError("choose an empty execution directory")
    output.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "datamechbench.paper_replay_worker",
        "--evidence-root",
        str(evidence_root.resolve()),
        "--output",
        str(output.resolve()),
        "--mode",
        mode,
        "--max-utility-calls",
        str(max_utility_calls),
    ]
    if finite_audit:
        command.append("--finite-audit")
    start = time.perf_counter()
    timed_out = False
    returncode = None
    with (output / "execution.log").open("w") as log:
        try:
            returncode = subprocess.run(
                command, stdout=log, stderr=subprocess.STDOUT, timeout=max_seconds, check=False
            ).returncode
        except subprocess.TimeoutExpired:
            timed_out = True
    path = output / "worker_report.json"
    worker = json.loads(path.read_text()) if path.is_file() else None
    report = dict(
        valid=not timed_out and returncode == 0 and worker is not None and worker["valid"],
        status="wall_budget_exhausted"
        if timed_out
        else "utility_budget_exhausted"
        if worker and worker.get("utility_budget_exhausted")
        else "completed"
        if returncode == 0
        else "failed",
        mode=mode,
        max_seconds=max_seconds,
        max_mechanism_utility_calls=max_utility_calls,
        wall_seconds=time.perf_counter() - start,
        exit_code=returncode,
        worker=worker,
        scope="Runs on safe processed numerical snapshots. Full means model refit, mechanism execution, outcome metric/oracle and contrast checks, not source recollection, general incentive/DP certification or external-user validation. Optional finite report audit remains a separate finite-domain check.",
    )
    (output / "execution_report.json").write_text(
        json.dumps(report, sort_keys=True, indent=2) + "\n"
    )
    return report
