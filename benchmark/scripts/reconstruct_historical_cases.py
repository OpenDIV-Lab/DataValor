import argparse
import hashlib
import json
import shutil
import time
from pathlib import Path

import yaml
from datamechbench.heldout_sources import CalibratedTradeProfile, build_owner_dataset_from_arff
from datamechbench.historical_replay import historical_evaluators, save_cases, verify_historical
from datamechbench.reference_evaluation import audit_reference_results
from datamechbench.report import load_jsonl_results
from datamechbench.settings.heldout import (
    make_heldout_procurement_cases,
    make_heldout_trading_cases,
    make_heldout_valuation_cases,
)

p = argparse.ArgumentParser(
    description="Reconstruct historical cases from the declared local source-data benchmark and retain original outcome hashes."
)
p.add_argument("--source-benchmark", type=Path, required=True)
p.add_argument("--output-benchmark", type=Path, default=Path(__file__).resolve().parents[1])
a = p.parse_args()
source = a.source_benchmark
target = a.output_benchmark
for name, config_name, data_name in [
    ("kdd_heldout_confirmatory", "kdd_heldout_confirmatory_v5.yaml", "heldout"),
    ("kdd_heldout_replication_v2", "kdd_heldout_replication_v2.yaml", "replication_v2"),
]:
    start = time.monotonic()
    out = target / "outputs" / name
    out.mkdir(exist_ok=True)
    for n in [
        "raw_results.jsonl",
        "reference_outcome_audit.json",
        "oracle_certificate.json",
        "confirmatory_contrasts.json",
    ]:
        shutil.copy2(source / "outputs" / name / n, out / n)
    config = yaml.safe_load((source / "configs" / config_name).read_text())
    shutil.copy2(source / "configs" / config_name, out / "source_config.yaml")
    expected = json.loads((out / "reference_outcome_audit.json").read_text())["result_sha256"]
    assert hashlib.sha256((out / "raw_results.jsonl").read_bytes()).hexdigest() == expected
    data = source / "data" / data_name
    datasets = {}
    source_receipts = []
    for spec in config["sources"]["valuation"]:
        defaults = {
            44: ("spambase-44.arff", "class"),
            31: ("credit-g-31.arff", "class"),
            1461: ("bank-marketing-1461.arff", "Class"),
        }
        filename, target_name = (
            (spec["raw_filename"], spec["target_attribute"])
            if "raw_filename" in spec
            else defaults[spec["openml_id"]]
        )
        raw = data / "raw/openml" / filename
        assert (
            hashlib.md5(raw.read_bytes(), usedforsecurity=False).hexdigest() == spec["expected_md5"]
        )
        datasets[spec["source_id"]] = build_owner_dataset_from_arff(
            raw,
            dataset_id=spec["source_id"],
            target_attribute=target_name,
            seed=config["transformations"]["valuation"]["split_seed"],
            maximum_rows=config["transformations"]["valuation"]["maximum_rows"],
        )
        source_receipts.append(
            dict(
                source=spec,
                raw_sha256=hashlib.sha256(raw.read_bytes()).hexdigest(),
                dataset_hash=datasets[spec["source_id"]].dataset_hash,
            )
        )
    costs = {
        spec["block_id"]: json.loads(
            (data / "processed" / f"{spec['source_id']}-costs.json").read_text()
        )["calibrated_costs"]
        for spec in config["sources"]["procurement"]
    }
    profiles = {}
    blocks = {}
    for path in sorted((data / "processed").glob("elexon-*-type-profiles.json")):
        x = json.loads(path.read_text())
        block = x["block_id"]
        for size, v in x["profiles"].items():
            key = f"{block}-n{size}"
            profiles[key] = CalibratedTradeProfile(
                tuple(v["buyer_values"]),
                tuple(v["seller_costs"]),
                v["source_row_count"],
                v["retained_bid_count"],
                v["retained_offer_count"],
            )
            blocks[key] = block
    print(name, "loaded sources", time.monotonic() - start, flush=True)
    cases = dict(
        valuation=make_heldout_valuation_cases(
            datasets,
            independent_blocks={
                s["source_id"]: s["block_id"] for s in config["sources"]["valuation"]
            },
        ),
        procurement=make_heldout_procurement_cases(datasets, costs),
        trading=make_heldout_trading_cases(profiles, independent_blocks=blocks),
    )
    print(name, "built cases", time.monotonic() - start, flush=True)
    audit = audit_reference_results(
        load_jsonl_results(out / "raw_results.jsonl"),
        cases=cases,
        metric_evaluators=historical_evaluators(),
    ).to_dict()
    print(
        name,
        "audit",
        audit["passed"],
        audit["recomputed_metric_count"],
        "mismatches",
        len(audit["metric_mismatches"]),
        "seconds",
        time.monotonic() - start,
        flush=True,
    )
    (out / "reconstruction_audit.json").write_text(json.dumps(audit, indent=2) + "\n")
    assert audit["passed"]
    save_cases(cases, out / "case_snapshot")
    (out / "source_reconstruction_receipt.json").write_text(
        json.dumps(
            dict(
                sources=source_receipts,
                scope="Source reconstruction after independent review, not at-run snapshots; original outcome hash preserved.",
                seconds=time.monotonic() - start,
            ),
            indent=2,
        )
        + "\n"
    )
    verification = verify_historical(out)
    (target / "evidence" / f"{name}_portable_replay.json").write_text(
        json.dumps(verification, indent=2) + "\n"
    )
    print(name, "portable_replay", verification["valid"], flush=True)
    assert verification["valid"]
