#!/usr/bin/env python3
"""Fetch/verify exact public ARFF sources; raw data retain their original terms."""

import argparse
import hashlib
import json
import urllib.request
from pathlib import Path


def verify_metadata(data, expected):
    actual = json.loads(data)["data_set_description"]
    if any(actual.get(k) != v for k, v in expected.items()):
        raise ValueError("source metadata semantic identity changed")


def main():
    root = Path(__file__).resolve().parents[2]
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=root)
    p.add_argument(
        "--fetch",
        action="store_true",
        help="download missing sources; otherwise verify local files only",
    )
    a = p.parse_args()
    plan = json.loads((root / "benchmark/reproduction/feature_source_fetch_plan.json").read_text())
    records = []
    for source in plan["sources"]:
        target = a.root / source["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists() and a.fetch:
            with urllib.request.urlopen(source["url"], timeout=120) as response:
                data = response.read(source["bytes"] + 1)
            if len(data) != source["bytes"] or hashlib.sha256(data).hexdigest() != source["sha256"]:
                raise ValueError("download byte/hash mismatch: " + source["path"])
            temporary = target.with_suffix(".download")
            temporary.write_bytes(data)
            temporary.replace(target)
        if (
            not target.is_file()
            or target.stat().st_size != source["bytes"]
            or hashlib.sha256(target.read_bytes()).hexdigest() != source["sha256"]
        ):
            raise ValueError("missing or changed source: " + source["path"])
        if "metadata_path" in source:
            metadata = a.root / source["metadata_path"]
            if not metadata.exists() and a.fetch:
                with urllib.request.urlopen(source["metadata_url"], timeout=120) as response:
                    data = response.read(8 * 1024 * 1024 + 1)
                if len(data) > 8 * 1024 * 1024:
                    raise ValueError("metadata exceeds size budget")
                verify_metadata(data, source["metadata_expected"])
                metadata.write_bytes(data)
            if not metadata.is_file():
                raise ValueError("missing source metadata: " + str(metadata))
            verify_metadata(metadata.read_bytes(), source["metadata_expected"])
        records.append(dict(path=source["path"], sha256=source["sha256"], valid=True))
    report = dict(
        valid=True,
        source_count=len(records),
        sources=records,
        network_fetch_requested=a.fetch,
        scope=plan["scope"],
    )
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
