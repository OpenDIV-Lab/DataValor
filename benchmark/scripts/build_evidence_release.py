#!/usr/bin/env python3
"""Rebuild one declared held-out evidence wave with the native runner."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from datamechbench.evidence_release import DEFAULT_EVIDENCE_RELEASE, load_evidence_release


ROOT = Path(__file__).resolve().parents[2]
BENCHMARK = ROOT / "benchmark"
RUNNER = BENCHMARK / "scripts" / "run_heldout_confirmation.py"
WAVES = ("heldout_v1", "replication_v2")
DATA_ROOTS = {
    "heldout_v1": BENCHMARK / "data" / "heldout",
    "replication_v2": BENCHMARK / "data" / "replication_v2",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wave", required=True, choices=WAVES)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_EVIDENCE_RELEASE)
    parser.add_argument("--reuse-results", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    release = load_evidence_release(args.catalog)
    wave = release.waves[args.wave]
    command = [
        sys.executable,
        str(RUNNER),
        "--config", str(wave.config),
        "--protocol", str(wave.protocol),
        "--output", str(wave.results.parent),
        "--manifest", str(wave.evidence_manifest),
        "--data-root", str(DATA_ROOTS[args.wave]),
        "--run-name", f"datamechbench-{args.wave}",
    ]
    if args.reuse_results:
        command.append("--reuse-results")
    completed = subprocess.run(command, check=False)
    return int(completed.returncode)


if __name__ == "__main__":
    raise SystemExit(main())
