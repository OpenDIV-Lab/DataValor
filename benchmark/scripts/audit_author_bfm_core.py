#!/usr/bin/env python3
"""Numerically compare a user-supplied pinned author core without vendoring it.

Only the original BFM-VM header is used; an explicit finite-oracle host replaces
the application-specific data interface. No upstream code is redistributed.
"""

import argparse
import hashlib
import json
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path

import numpy as np
from datamechbench.methods.bfm_vm import allocate_bfm_vm
from datamechbench.models import ProcurementInput
from datamechbench.resource_artifacts import seal_artifacts

root = Path(__file__).resolve().parents[1]
p = argparse.ArgumentParser(description=__doc__)
p.add_argument("--author-header", type=Path, required=True)
p.add_argument("--output", type=Path, default=root / "outputs/author_bfm_core_v1")
p.add_argument("--build-directory", type=Path, required=True)
a = p.parse_args()
a.output.mkdir(parents=True, exist_ok=True)
a.build_directory.mkdir(parents=True, exist_ok=True)
header_hash = hashlib.sha256(a.author_header.read_bytes()).hexdigest()
expected = "4b377288e5c817349602c6426644a3b9c5a07403284de3350daae5ee326bc61c"
if header_hash != expected:
    raise ValueError("author header does not match pinned source SHA256")
shutil.copy2(a.author_header, a.build_directory / "BFM-VM.h")
shutil.copy2(
    root / "reproduction/source_adapters/bfm_oracle_host.hpp", a.build_directory / "TripleEagleNm.h"
)
shutil.copy2(
    root / "reproduction/source_adapters/bfm_core_host.cpp", a.build_directory / "main.cpp"
)
subprocess.run(
    [
        "g++",
        "-std=c++17",
        "-O2",
        str(a.build_directory / "main.cpp"),
        "-o",
        str(a.build_directory / "author-core"),
    ],
    check=True,
    capture_output=True,
)
fixtures = []
for kind in ["additive", "coverage", "cut"]:
    for n in [3, 5, 8]:
        for seed in [401, 409, 419, 431]:
            rng = np.random.default_rng(seed + n)
            budget = 10.0
            costs = rng.uniform(0.5, 5.0, size=n).tolist()
            weights = rng.uniform(0.1, 2.0, size=n)
            coverage = rng.uniform(size=(n, 9)) > 0.45
            edges = rng.uniform(size=(n, n))
            edges = (edges + edges.T) / 2
            np.fill_diagonal(edges, 0)
            table = []
            for mask in range(1 << n):
                chosen = [i for i in range(n) if mask >> i & 1]
                if kind == "additive":
                    v = sum(weights[i] for i in chosen)
                elif kind == "coverage":
                    v = float(np.any(coverage[chosen], axis=0).sum()) if chosen else 0.0
                else:
                    v = sum(edges[i, j] for i in chosen for j in range(n) if j not in chosen)
                table.append(float(v))
            fixtures.append(
                dict(
                    id=f"{kind}-n{n}-s{seed}",
                    kind=kind,
                    scope="all_sellers_affordable",
                    n=n,
                    budget=budget,
                    costs=costs,
                    table=table,
                )
            )
for weights, costs in [([100, 2, 1], [11, 1, 1]), ([5, 4, 3], [30, 20, 1]), ([0, 0, 0], [1, 1, 1])]:
    table = [float(sum(weights[i] for i in range(3) if m >> i & 1)) for m in range(8)]
    fixtures.append(
        dict(
            id=f"structural-edge-{len(fixtures)}",
            kind="additive",
            scope="structural_boundary",
            n=3,
            budget=10.0,
            costs=costs,
            table=table,
        )
    )
inputs = (
    "\n".join(" ".join(map(str, [f["n"], f["budget"], *f["costs"], *f["table"]])) for f in fixtures)
    + "\n"
)
run = subprocess.run(
    [str(a.build_directory / "author-core")],
    input=inputs,
    text=True,
    capture_output=True,
    timeout=60,
    check=True,
)
external = [json.loads(s) for s in run.stdout.splitlines()]
assert len(external) == len(fixtures)
rows = []
for fixture, author in zip(fixtures, external, strict=True):
    n = fixture["n"]
    owners = tuple(f"o{i}" for i in range(n))

    def utility(ids):
        return fixture["table"][sum(1 << owners.index(o) for o in set(ids))]

    public = ProcurementInput(
        owners,
        {o: Decimal(str(fixture["costs"][i])) for i, o in enumerate(owners)},
        Decimal(str(fixture["budget"])),
        utility,
        {o: fixture["table"][1 << i] for i, o in enumerate(owners)},
    )
    native = allocate_bfm_vm(public)
    native_selection = [owners.index(o) for o in native.selected_ids]
    native_pay = {owners.index(p.payee_id): float(p.amount) for p in native.payments}
    author_pay = dict(zip(author["selected"], author["payments"], strict=True))
    difference = max(
        [abs(author_pay[i] - native_pay[i]) for i in set(author_pay) & set(native_pay)] or [0.0]
    )
    same_set = set(author["selected"]) == set(native_selection)
    same_payment = same_set and difference <= 1e-6
    author_ir = all(author_pay[i] + 1e-6 >= fixture["costs"][i] for i in author["selected"])
    rows.append(
        dict(
            fixture_id=fixture["id"],
            scope=fixture["scope"],
            kind=fixture["kind"],
            author=author,
            native=dict(
                selected=native_selection, payments=native_pay, value=utility(native.selected_ids)
            ),
            same_selected_set=same_set,
            payments_agree=same_payment,
            maximum_common_payment_difference=difference,
            author_seller_ir=author_ir,
            author_hard_budget=author["payment"] <= fixture["budget"] + 1e-6,
        )
    )
summary = dict(
    fixture_count=len(rows),
    all_affordable_fixtures=sum(r["scope"] == "all_sellers_affordable" for r in rows),
    selected_set_agreements=sum(r["same_selected_set"] for r in rows),
    payment_agreements=sum(r["payments_agree"] for r in rows),
    structural_boundary_mismatches=sum(
        not r["same_selected_set"] for r in rows if r["scope"] == "structural_boundary"
    ),
    source_header_sha256=header_hash,
    source_commit="82f97be91f4404a9f943c5ebf3d60a272a76a13d",
    native_implementation="paper Algorithm2 with eligible-singleton filter and owner-locked sequences",
    source_distribution="fetch-only; original header not included in release",
    source_reuse_license_verified=False,
    comparison_scope="Pinned external author BFM-VM core on a benchmark-owned finite value-oracle host; application objective replaced explicitly. Agreement is fixture-scoped. Known paper/source differences retained, not repaired. No external-parity promotion unless the relevant comparisons actually agree.",
    new_headline_external_validation_count=0,
)
(a.output / "fixtures.json").write_text(json.dumps(fixtures, sort_keys=True, indent=2) + "\n")
(a.output / "comparisons.json").write_text(json.dumps(rows, sort_keys=True, indent=2) + "\n")
(a.output / "summary.json").write_text(json.dumps(summary, sort_keys=True, indent=2) + "\n")
seal_artifacts(
    a.output,
    [
        Path(__file__),
        root / "src/datamechbench/methods/bfm_vm.py",
        root / "reproduction/source_adapters/bfm_oracle_host.hpp",
        root / "reproduction/source_adapters/bfm_core_host.cpp",
    ],
)
print(json.dumps(summary, indent=2))
