"""Run optional integration tests in a temporary copy using a trusted local checkout."""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "fixtures", type=Path, help="Local benchmark directory with optional inputs"
    )
    args = parser.parse_args()
    fixtures = args.fixtures.resolve()
    bench = Path(__file__).resolve().parents[1]
    selection = bench / "reproduction/linked_optional_tests.txt"
    with TemporaryDirectory() as work:
        root = Path(work)
        target = root / "benchmark"

        def copy(source, dest):
            shutil.copytree(
                source, dest, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache")
            )

        copy(bench.parent / "src", root / "src")
        for name in ["src", "tests", "scripts", "configs", "catalog", "evidence"]:
            copy(bench / name, target / name)
        for name in [
            "outputs",
            "data/external/ai_data_deals_cc_by_4",
            "external/regression_msr_official",
            "external/svarm_official",
        ]:
            copy(fixtures / name, target / name)
        for name in [
            "kdd_triple_eagle_extension.yaml",
            "kdd_triple_eagle_baseline_completion.yaml",
        ]:
            shutil.copyfile(fixtures / "configs" / name, target / "configs" / name)
        for new, old in [
            ("heldout_confirmatory", "kdd_heldout_confirmatory"),
            ("heldout_replication", "kdd_heldout_replication_v2"),
        ]:
            if not (target / "outputs" / new).exists():
                copy(target / "outputs" / old, target / "outputs" / new)
        env = dict(
            os.environ,
            PYTHONPATH=os.pathsep.join(["benchmark/src", "src"]),
            OMP_NUM_THREADS="1",
            MKL_NUM_THREADS="1",
            OPENBLAS_NUM_THREADS="1",
        )
        report = root / "optional.xml"
        subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "pytest",
                "-q",
                "-rs",
                "-p",
                "no:cacheprovider",
                "--tb=short",
                "--junitxml",
                str(report),
                "@" + str(selection),
            ],
            cwd=root,
            env=env,
            check=True,
        )
        from xml.etree import ElementTree

        tree = ElementTree.parse(report)
        if tree.findall(".//skipped") or len(tree.findall(".//testcase")) != len(
            selection.read_text().splitlines()
        ):
            raise RuntimeError("optional checks incomplete")


if __name__ == "__main__":
    main()
