"""Feature-visible procurement with task utility kept separate from design utility.

All mechanisms see the same normalized monotone-submodular feature objective.
Labels enter only the downstream evaluator. Source price shapes are specified
cost scenarios, not paired observations of owners' private preferences.
"""

from __future__ import annotations

import hashlib
import json
import time
import warnings
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import numpy as np
import yaml
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import pairwise_distances
from sklearn.preprocessing import StandardScaler

from .heldout_sources import build_owner_dataset_from_arff
from .models import AllocationRecord, MarketOutcome, PaymentRecord, ProcurementInput
from .outcomes import serialize_outcome
from .registry import validate_output
from .resource_artifacts import seal_artifacts, sha256
from .runner import build_registry
from .task_games import load_task, owner_partition


def mask_key(selected, owners):
    positions = {o: i for i, o in enumerate(owners)}
    if not set(selected) <= set(owners):
        raise ValueError("unknown owner")
    return sum(1 << positions[o] for o in set(selected))


def feature_table(coverage):
    n = len(coverage)
    values = np.zeros(1 << n)
    maxima = np.zeros((1 << n, coverage.shape[1]))
    for mask in range(1, 1 << n):
        bit = mask & -mask
        i = bit.bit_length() - 1
        maxima[mask] = np.maximum(maxima[mask ^ bit], coverage[i])
        values[mask] = maxima[mask].mean()
    return values


def control(name, case, seed):
    selected = []
    spent = Decimal(0)
    remaining = list(case.seller_ids)
    rng = np.random.default_rng(seed)
    if name == "uniform_random":
        remaining = [remaining[i] for i in rng.permutation(len(remaining))]
    if name == "cheapest_first":
        remaining.sort(key=lambda o: (case.reported_costs[o], o))
    if name != "buy_nothing":
        while remaining:
            if name == "density_greedy":
                base = case.utility(selected)
                remaining.sort(
                    key=lambda o: (
                        -(case.utility([*selected, o]) - base) / float(case.reported_costs[o]),
                        o,
                    )
                )
            o = remaining.pop(0)
            if spent + case.reported_costs[o] > case.budget:
                continue
            selected.append(o)
            spent += case.reported_costs[o]
    return MarketOutcome(
        selected_ids=tuple(selected),
        allocations=tuple(AllocationRecord(o, "buyer", (o,)) for o in selected),
        payments=tuple(
            PaymentRecord("buyer", o, case.reported_costs[o], "posted_control", (o,))
            for o in selected
        ),
    )


def load_family(family, protocol, root):
    if family.startswith("openml-") and int(family.split("-")[1]) in {
        50,
        54,
        151,
        1590,
        1479,
        1480,
        38,
        46,
    }:
        number = int(family.split("-")[1])
        base = root / "benchmark/data/fresh_confirmation"
        description = json.loads((base / f"{number}.metadata.json").read_text())[
            "data_set_description"
        ]
        raw = base / f"{number}.arff"
        if (
            hashlib.md5(raw.read_bytes(), usedforsecurity=False).hexdigest()
            != description["md5_checksum"]
        ):
            raise ValueError("source MD5 mismatch")
        return (
            build_owner_dataset_from_arff(
                raw,
                dataset_id=family,
                target_attribute=description["default_target_attribute"],
                seed=protocol["split_seed"],
                maximum_rows=protocol["maximum_rows"],
                categorical_encoding=protocol.get("representation", "ordinal"),
                category_seed=protocol.get("category_seed", 0),
            ),
            "classification",
            sha256(raw),
        )
    if family.startswith("openml-") and "representation" in protocol:
        from .direct_market_transfer import OPENML_FILES

        filename, target = OPENML_FILES[int(family.split("-")[1])]
        raw = root / "benchmark/data/heldout/raw/openml" / filename
        return (
            build_owner_dataset_from_arff(
                raw,
                dataset_id=family,
                target_attribute=target,
                seed=protocol["split_seed"],
                maximum_rows=protocol["maximum_rows"],
                categorical_encoding=protocol["representation"],
                category_seed=protocol.get("category_seed", 0),
            ),
            "classification",
            sha256(raw),
        )
    return load_task(family, protocol["split_seed"], protocol["maximum_rows"], root)


def model_tables(dataset, task, groups):
    """Only evaluator fits consume labels; values are never sent to selection."""
    owners = tuple(groups)
    test = []
    fits = 0
    convergence = 0
    start = time.perf_counter()
    scale = StandardScaler().fit(dataset.x_train)
    x = scale.transform(dataset.x_train)
    xt = scale.transform(dataset.x_test)
    for mask in range(1 << len(owners)):
        rows = [i for j, o in enumerate(owners) if mask >> j & 1 for i in groups[o]]
        if not rows:
            # A no-purchase predictor cannot use labels belonging to unbought owners.
            # Uniform guessing is scored in expectation on the evaluator's task vocabulary.
            if task == "classification":
                test.append(1.0 / len(np.unique(dataset.y_train)))
                continue
            pred = np.zeros(len(dataset.y_test))  # fixed zero, in original target units
        elif task == "classification" and len(np.unique(dataset.y_train[rows])) < 2:
            pred = np.full(len(dataset.y_test), dataset.y_train[rows][0])
        else:
            model = (
                LogisticRegression(max_iter=2000, random_state=dataset.split_seed)
                if task == "classification"
                else Ridge(alpha=1.0)
            )
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always", ConvergenceWarning)
                model.fit(x[rows], dataset.y_train[rows])
            convergence += sum(isinstance(w.message, ConvergenceWarning) for w in caught)
            pred = model.predict(xt)
            fits += 1
        if task == "classification":
            test.append(float(np.mean(pred == dataset.y_test)))
        else:
            test.append(
                float(
                    1
                    / (
                        1
                        + np.mean((pred - dataset.y_test) ** 2)
                        / max(float(np.var(dataset.y_train)), 1e-12)
                    )
                )
            )
    return test, dict(
        model_fits=fits, convergence_warnings=convergence, model_seconds=time.perf_counter() - start
    )


def run_feature_market(
    protocol_path: Path, output: Path, root: Path, *, freeze_record_path: Path | None = None
):
    if output.exists() and any(output.iterdir()):
        raise ValueError("empty output required")
    output.mkdir(parents=True, exist_ok=True)
    protocol = yaml.safe_load(protocol_path.read_text())
    freeze = json.loads(
        (
            freeze_record_path or root / "benchmark/evidence/feature_contract_market_freeze.json"
        ).read_text()
    )
    if sha256(protocol_path) != freeze["protocol_sha256"]:
        raise ValueError("protocol freeze mismatch")
    profiles = json.loads((root / protocol["price_profile_source"]).read_text())["cohorts"]
    registry = build_registry()
    specs = {m: registry.create(m).spec for m in protocol["procurement_methods"]}
    records = []
    case_inventory = []
    status = Counter()
    allrows = 0
    started = time.perf_counter()
    (output / "frozen_protocol.yaml").write_bytes(protocol_path.read_bytes())
    (output / "freeze_record.json").write_text(json.dumps(freeze, indent=2) + "\n")
    (output / "price_profiles.json").write_text(
        json.dumps(profiles, sort_keys=True, indent=2) + "\n"
    )
    (output / "games").mkdir()
    with (output / "outcomes.jsonl").open("w") as stream:
        for family in protocol["dataset_families"]:
            ds, task, digest = load_family(family, protocol, root)
            model_ds = ds
            if protocol.get("task_representation"):
                model_ds, _, _ = load_family(
                    family, {**protocol, "representation": protocol["task_representation"]}, root
                )
                if not (
                    np.array_equal(ds.train_indices, model_ds.train_indices)
                    and np.array_equal(ds.y_train, model_ds.y_train)
                    and np.array_equal(ds.y_test, model_ds.y_test)
                ):
                    raise ValueError(
                        "design and task representations changed source/split identity"
                    )
            scale = StandardScaler().fit(ds.x_train)
            x = scale.transform(ds.x_train)
            design = scale.transform(ds.x_validation[: protocol["design_point_cap"]])
            dims = min(protocol["pca_dimensions"], x.shape[1], len(x) - 1)
            pca = PCA(n_components=dims, svd_solver="full").fit(x)
            x = pca.transform(x)
            design = pca.transform(design)
            distances = pairwise_distances(x, design)
            median = max(float(np.median(distances)), 1e-12)
            for partition in protocol["owner_partitions"]:
                groups = (
                    owner_partition(ds.y_train, protocol["owner_count"], "iid", ds.split_seed)
                    if partition == "iid"
                    else {}
                )
                # Cluster labels must be fitted once, independent of every cost/method.
                if partition == "feature_cluster":
                    labels = KMeans(
                        n_clusters=protocol["owner_count"], random_state=ds.split_seed, n_init=10
                    ).fit_predict(x)
                    groups = {
                        f"o{i}": tuple(map(int, np.flatnonzero(labels == i)))
                        for i in range(protocol["owner_count"])
                    }
                owners = tuple(groups)
                test, model_cost = model_tables(model_ds, task, groups)
                for width in protocol["design_bandwidth_scales"]:
                    game_id = f"{family}--{partition}--w{width}"
                    similarities = np.exp(-0.5 * (distances / (width * median)) ** 2)
                    coverage = np.stack(
                        [
                            similarities[list(groups[o])].max(axis=0)
                            if groups[o]
                            else np.zeros(len(design))
                            for o in owners
                        ]
                    )
                    values = feature_table(coverage)
                    monotone = all(
                        values[m | 1 << i] + 1e-12 >= values[m]
                        for m in range(len(values))
                        for i in range(len(owners))
                    )
                    submodular = all(
                        values[m | 1 << i] + values[m | 1 << j] + 1e-12
                        >= values[m] + values[m | 1 << i | 1 << j]
                        for m in range(len(values))
                        for i in range(len(owners))
                        for j in range(i)
                        if not (m >> i & 1 or m >> j & 1)
                    )
                    if not (monotone and submodular):
                        raise ValueError("feature objective property failure")
                    record = dict(
                        game_id=game_id,
                        dataset_family=family,
                        task=task,
                        representation=protocol.get("representation", "ordinal"),
                        task_representation=protocol.get(
                            "task_representation", protocol.get("representation", "ordinal")
                        ),
                        partition=partition,
                        bandwidth_scale=width,
                        owner_ids=owners,
                        owner_rows={o: list(map(int, rows)) for o, rows in groups.items()},
                        source_hash=digest,
                        source_origin="constructed"
                        if family in {"openml-1479-hill-valley", "openml-50-tic-tac-toe"}
                        else "measurement_derived",
                        train_rows=len(ds.y_train),
                        design_rows=len(design),
                        test_rows=len(ds.y_test),
                        feature_dimensions=dims,
                        monotone=monotone,
                        submodular=submodular,
                        coverage_vectors=coverage.tolist(),
                        feature_utility=values.tolist(),
                        heldout_utility=test,
                        heldout_unit="accuracy"
                        if task == "classification"
                        else "1/(1+MSE/train_target_variance)",
                        **model_cost,
                    )
                    (output / "games" / f"{len(records):02d}.json").write_text(
                        json.dumps(record, sort_keys=True) + "\n"
                    )
                    records.append(record)
                    for cohort in profiles:
                        base = [Decimal(v) for v in cohort["reported_costs"].values()]
                        assert len(base) == len(owners)
                        for assignment in protocol["price_assignments"]:
                            ordered = sorted(base)
                            if assignment == "permuted":
                                order = np.random.default_rng(
                                    protocol["permutation_seed"]
                                ).permutation(len(owners))
                                costs = {o: ordered[int(order[i])] for i, o in enumerate(owners)}
                            else:
                                ranked = sorted(owners, key=lambda o: (len(groups[o]), o))
                                costs = dict(zip(ranked, ordered, strict=True))
                            for ratio in protocol["budget_ratios"]:
                                case_id = (
                                    f"{game_id}--{cohort['cohort_id']}--{assignment}--b{ratio}"
                                )
                                budget = sum(costs.values(), Decimal(0)) * Decimal(str(ratio))
                                totals = [
                                    sum(
                                        (costs[o] for i, o in enumerate(owners) if m >> i & 1),
                                        Decimal(0),
                                    )
                                    for m in range(len(values))
                                ]
                                feasible = [m for m, total in enumerate(totals) if total <= budget]
                                oracle = max(feasible, key=lambda m: (values[m], -m))
                                reference = float(values[oracle])
                                case_inventory.append(
                                    dict(
                                        case_id=case_id,
                                        game_id=game_id,
                                        cohort_id=cohort["cohort_id"],
                                        platform=cohort["platform"],
                                        price_mode=cohort["price_mode"],
                                        assignment=assignment,
                                        budget_ratio=ratio,
                                        budget=str(budget),
                                        costs={k: str(v) for k, v in costs.items()},
                                        oracle_mask=oracle,
                                        oracle_utility=reference,
                                    )
                                )
                                for method in [
                                    *protocol["procurement_methods"],
                                    *protocol["controls"],
                                ]:
                                    stochastic = (
                                        specs[method].stochastic
                                        if method in specs
                                        else method == "uniform_random"
                                    )
                                    for seed in (
                                        protocol["seeds"] if stochastic else protocol["seeds"][:1]
                                    ):
                                        calls = [0]

                                        def utility(ids):
                                            calls[0] += 1
                                            return float(values[mask_key(ids, owners)])

                                        public = ProcurementInput(
                                            owners,
                                            costs,
                                            budget,
                                            utility,
                                            {
                                                o: float(values[1 << i])
                                                for i, o in enumerate(owners)
                                            },
                                            metadata={
                                                "utility_information": "unlabeled_public_feature_facility_location"
                                            },
                                        )
                                        begin = time.perf_counter()
                                        row = dict(
                                            case_id=case_id,
                                            game_id=game_id,
                                            dataset_family=family,
                                            method_id=method,
                                            seed=seed,
                                            cohort_id=cohort["cohort_id"],
                                            platform=cohort["platform"],
                                            price_mode=cohort["price_mode"],
                                            partition=partition,
                                            bandwidth_scale=width,
                                            assignment=assignment,
                                            budget_ratio=ratio,
                                            status="completed",
                                            role="method"
                                            if method in specs
                                            else "non_strategic_control",
                                        )
                                        try:
                                            outcome = (
                                                registry.create(method).allocate(public, seed)
                                                if method in specs
                                                else control(method, public, seed)
                                            )
                                            if method in specs:
                                                validate_output(specs[method], public, outcome)
                                            mask = mask_key(outcome.selected_ids, owners)
                                            paid = defaultdict(lambda: Decimal(0))
                                            for payment in outcome.payments:
                                                paid[payment.payee_id] += payment.amount
                                            complete = set(paid) == set(outcome.selected_ids)
                                            total = sum(paid.values(), Decimal(0))
                                            ir = complete and all(
                                                paid[o] + Decimal("1e-9") >= costs[o]
                                                for o in outcome.selected_ids
                                            )
                                            hard = total <= budget + Decimal("1e-9")
                                            row.update(
                                                outcome=serialize_outcome("procurement", outcome),
                                                payment_complete=complete,
                                                hard_budget_feasible=hard,
                                                seller_ir=ir,
                                                qualified=complete and ir and hard,
                                                feature_utility=float(values[mask]),
                                                oracle_ratio=float(values[mask]) / reference
                                                if reference > 0
                                                else None,
                                                heldout_utility=test[mask],
                                                heldout_empty_utility=test[0],
                                                heldout_gain=test[mask] - test[0],
                                                total_payment=str(total),
                                            )
                                        except Exception as exc:
                                            row.update(
                                                status="failed",
                                                error=type(exc).__name__ + ":" + str(exc),
                                                qualified=False,
                                                outcome=None,
                                            )
                                        row.update(
                                            method_utility_calls=calls[0],
                                            seconds=time.perf_counter() - begin,
                                        )
                                        stream.write(json.dumps(row, sort_keys=True) + "\n")
                                        status[row["status"]] += 1
                                        allrows += 1
                    stream.flush()
                    print(
                        game_id,
                        "rows",
                        allrows,
                        "elapsed",
                        round(time.perf_counter() - started, 2),
                        flush=True,
                    )
    (output / "cases.json").write_text(json.dumps(case_inventory, sort_keys=True, indent=2) + "\n")
    (output / "task_inventory.json").write_text(
        json.dumps(
            [
                {
                    k: v
                    for k, v in r.items()
                    if k not in {"feature_utility", "heldout_utility", "coverage_vectors"}
                }
                for r in records
            ],
            sort_keys=True,
            indent=2,
        )
        + "\n"
    )
    summary = dict(
        game_count=len(records),
        dataset_family_count=len(protocol["dataset_families"]),
        case_count=len(case_inventory),
        outcome_count=allrows,
        status_counts=dict(status),
        measurement_derived_families=len(
            [
                f
                for f in protocol["dataset_families"]
                if f not in {"openml-1479-hill-valley", "openml-50-tic-tac-toe"}
            ]
        ),
        constructed_auxiliary_families=len(
            [
                f
                for f in protocol["dataset_families"]
                if f in {"openml-1479-hill-valley", "openml-50-tic-tac-toe"}
            ]
        ),
        all_games_monotone_submodular=True,
        model_fits=sum(r["model_fits"] for r in records)
        // len(protocol["design_bandwidth_scales"]),
        no_purchase_predictor="Expected uniform guess over evaluator task vocabulary for classification; fixed zero in original units for regression. Single-class purchases predict their purchased class. No unpurchased labels fit a predictor.",
        scope="Feature-visible posted cost scenarios with measured heldout ML utility; not observed private costs, transactions or a new confirmatory cohort.",
    )
    (output / "summary.json").write_text(json.dumps(summary, sort_keys=True, indent=2) + "\n")
    seal_artifacts(
        output,
        [
            Path(__file__),
            protocol_path,
            root / "benchmark/src/datamechbench/task_games.py",
            root / "benchmark/src/datamechbench/methods/procurement_truthful.py",
        ],
    )
    return summary
