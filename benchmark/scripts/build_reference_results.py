#!/usr/bin/env python3
"""Regenerate the compact three-track reference result surface."""

from __future__ import annotations

from pathlib import Path

from datamechbench.cli import main as benchmark_main

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPOSITORY_ROOT / "benchmark" / "configs" / "reference_core.yaml"


def main() -> int:
    return benchmark_main(["run", "--config", str(DEFAULT_CONFIG)])


if __name__ == "__main__":
    raise SystemExit(main())
