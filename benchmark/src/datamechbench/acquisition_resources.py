"""Feature-visible acquisition policies with posted payments and label separation."""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
from scipy.optimize import minimize_scalar
from sklearn.decomposition import PCA
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import pairwise_distances
from sklearn.preprocessing import StandardScaler

from ._vendor.daved import frank_wolfe as author
from .resource_artifacts import seal_artifacts
from .task_games import load_task


def daved_native_weights(seller, buyer, costs, iterations, *, refresh_loss=False):
    """Independent NumPy realization of the source FW specialization.

    Matches the author's cost-adjusted gradient, bounded scalar line search,
    rank-one update, and 50-step inverse refresh. The pinned author version
    reuses its initial scalar loss during line search; refresh_loss exposes a
    separately labeled current-objective variant. No labels enter either core.
    """
    n, d = seller.shape
    weights = np.ones(n) / n
    inverse = np.linalg.pinv(seller.T @ np.diag(weights) @ seller)
    loss = np.mean((buyer @ inverse) * buyer) * d
    for iteration in range(iterations):
        if iteration % 50 == 0:
            inverse = np.linalg.pinv(seller.T @ np.diag(weights) @ seller)
        gradient = np.mean((seller @ inverse @ buyer.T) ** 2, axis=1)
        gradient *= 1 / costs
        coordinate = int(np.argmax(gradient))
        x = seller[coordinate]
        a = loss
        b = np.mean(((x @ inverse) @ buyer.T) ** 2)
        c = x @ inverse @ x
        step = minimize_scalar(
            lambda t: (1 / (1 - t)) * (a - (t * b) / (1 - t * (1 - c))), bounds=(0, 0.9)
        ).x
        weights *= 1 - step
        weights[coordinate] += step
        inverse /= 1 - step
        left = inverse @ (step * x)
        right = x @ inverse
        inverse = inverse - (left[:, None] @ right[None, :]) / (1 + x @ left)
        if refresh_loss:
            loss = np.mean((buyer @ inverse) * buyer) * d
    return weights


def author_weights(seller, buyer, costs, iterations):
    progress = author.tqdm
    author.tqdm = lambda values: values
    try:
        result = author.design_selection(
            seller,
            np.zeros(len(seller)),
            buyer,
            np.zeros(len(buyer)),
            num_select=min(10, len(seller)),
            num_iters=iterations,
            costs=costs,
            sampling_selection_error=False,
        )
    finally:
        author.tqdm = progress
    return result["weights"]


def select_policy(method, seller, buyer, costs, budget, iterations, seed):
    """Only features, costs, and public protocol arguments cross this boundary."""
    costs = np.asarray(costs, dtype=float)
    n, d = seller.shape
    if len(costs) != n or not np.isfinite(costs).all() or np.any(costs <= 0):
        raise ValueError("positive finite prices required")
    if method == "apricot_facility":
        from apricot import FacilityLocationSelection

        distances = pairwise_distances(seller)
        similarities = distances.max() - distances
        selection = FacilityLocationSelection(
            float(budget), metric="precomputed", optimizer="naive", random_state=seed
        )
        selection.fit(similarities, sample_cost=costs)
        return selection.ranking.tolist()
    if method == "a_optimal_greedy":
        inverse = np.eye(d)
        remaining = set(range(n))
        selected = []
        spent = 0.0
        covariance = buyer.T @ buyer / len(buyer)
        while True:
            choices = []
            for i in sorted(remaining):
                if spent + costs[i] > budget + 1e-10:
                    continue
                vector = inverse @ seller[i]
                gain = float(vector @ covariance @ vector / (1 + seller[i] @ vector))
                choices.append((gain / costs[i], -i, gain))
            if not choices:
                break
            _, negative_i, gain = max(choices)
            if gain <= 0:
                break
            i = -negative_i
            selected.append(i)
            remaining.remove(i)
            spent += costs[i]
            vector = inverse @ seller[i]
            inverse -= np.outer(vector, vector) / (1 + seller[i] @ vector)
        return selected
    if method in {"daved_author", "daved_refreshed_loss"}:
        weights = (
            author_weights(seller, buyer, costs, iterations)
            if method == "daved_author"
            else daved_native_weights(seller, buyer, costs, iterations, refresh_loss=True)
        )
        order = sorted(range(n), key=lambda i: (-weights[i], i))
    elif method == "leverage_per_cost":
        inverse = np.linalg.pinv(seller.T @ seller)
        leverage = np.mean((seller @ inverse @ buyer.T) ** 2, axis=1) / costs
        order = sorted(range(n), key=lambda i: (-leverage[i], i))
    elif method == "uniform_random":
        order = np.random.default_rng(seed).permutation(n).tolist()
    elif method == "cheapest_first":
        order = sorted(range(n), key=lambda i: (costs[i], i))
    else:
        raise ValueError(method)
    selected = []
    spent = 0.0
    for index in order:
        if spent + costs[index] <= budget + 1e-10:
            selected.append(index)
            spent += costs[index]
    return selected


def external_core_parity(output: Path):
    rows = []
    for seed in [197, 211, 233, 251]:
        rng = np.random.default_rng(seed)
        seller = rng.normal(size=(24, 4))
        buyer = rng.normal(size=(11, 4))
        costs = rng.uniform(0.2, 1.0, 24)
        for iterations in [7, 53]:
            upstream = author_weights(seller, buyer, costs, iterations)
            local = daved_native_weights(seller, buyer, costs, iterations)
            difference = float(np.max(np.abs(local - upstream)))

            def rounded(weights):
                selected = []
                spent = 0.0
                budget = float(costs.sum() * 0.3)
                for i in sorted(range(len(costs)), key=lambda i: (-weights[i], i)):
                    if spent + costs[i] <= budget + 1e-10:
                        selected.append(i)
                        spent += costs[i]
                return selected

            rows.append(
                dict(
                    seed=seed,
                    iterations=iterations,
                    max_weight_difference=difference,
                    same_budget_rounding=rounded(upstream) == rounded(local),
                    rounding_budget=float(costs.sum() * 0.3),
                )
            )
    result = dict(
        fixture_count=len(rows),
        maximum_absolute_difference=max(r["max_weight_difference"] for r in rows),
        tolerance=1e-8,
        passed=all(r["max_weight_difference"] < 1e-8 and r["same_budget_rounding"] for r in rows),
        scope="Independent native feature-design core versus pinned author FW; not allocation/payment parity for the 17 historical headline families.",
        fixtures=rows,
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    return result


def run_acquisition_study(protocol, root: Path, output: Path, pilot=False):
    if output.exists() and any(output.iterdir()):
        raise ValueError("output must be empty")
    output.mkdir(parents=True, exist_ok=True)
    (output / "tasks").mkdir()
    settings = protocol["daved"]
    profiles = json.loads(
        (root / "benchmark/data/market_calibration/dadada_price_profiles.json").read_text()
    )
    cohort = next(
        c for c in profiles["cohorts"] if c["cohort_id"] == "aws-data-exchange--subscription"
    )
    observed = sorted(map(float, cohort["reported_costs"].values()))
    rows = []
    inventory = []
    # Pay the optional framework's one-time JIT/startup before cached-method timing.
    started = time.perf_counter()
    select_policy("apricot_facility", np.eye(4), np.eye(4), np.ones(4), 2, 1, 0)
    warmup = time.perf_counter() - started
    for family in settings["datasets"][:1] if pilot else settings["datasets"]:
        for seed in settings["split_seeds"][:1] if pilot else settings["split_seeds"]:
            started = time.perf_counter()
            dataset, task, digest = load_task(family, seed, settings["maximum_rows"], root)
            scaler = StandardScaler().fit(dataset.x_train)
            seller = scaler.transform(dataset.x_train)
            buyer = scaler.transform(dataset.x_validation)
            test = scaler.transform(dataset.x_test)
            dimension = min(settings["projection_dimension"], seller.shape[1], len(seller))
            projector = PCA(dimension, svd_solver="full").fit(seller)
            seller = projector.transform(seller)
            buyer = projector.transform(buyer)
            test = projector.transform(test)
            costs = np.quantile(observed, (np.arange(len(seller)) + 0.5) / len(seller))
            np.random.default_rng(761).shuffle(costs)
            identity = f"{family}-s{seed}"
            np.savez_compressed(
                output / "tasks" / f"{identity}.npz",
                seller=seller,
                buyer=buyer,
                test=test,
                costs=costs,
                y_train=dataset.y_train,
                y_test=dataset.y_test,
            )
            inventory.append(
                dict(
                    task_id=identity,
                    family=family,
                    task=task,
                    split_seed=seed,
                    source_sha256=digest,
                    seller_rows=len(seller),
                    buyer_design_rows=len(buyer),
                    test_rows=len(test),
                    dimension=dimension,
                    preprocessing_seconds=time.perf_counter() - started,
                    train_indices=dataset.train_indices.tolist(),
                    validation_indices=dataset.validation_indices.tolist(),
                    test_indices=dataset.test_indices.tolist(),
                )
            )
            for ratio in settings["budget_ratios"]:
                for iterations in settings["iterations"][:1] if pilot else settings["iterations"]:
                    budget = float(costs.sum() * ratio)
                    for method in settings["methods"]:
                        row = dict(
                            task_id=identity,
                            family=family,
                            budget_ratio=ratio,
                            budget=budget,
                            iterations=iterations,
                            method_id=method,
                            seed=seed,
                        )
                        started = time.perf_counter()
                        try:
                            selected = select_policy(
                                method, seller, buyer, costs, budget, iterations, seed
                            )
                            selection_seconds = time.perf_counter() - started
                            if len(set(selected)) != len(selected) or any(
                                i < 0 or i >= len(seller) for i in selected
                            ):
                                raise ValueError("invalid selected IDs")
                            payment = float(sum(costs[selected]))
                            feasible = payment <= budget + 1e-8
                            fit_started = time.perf_counter()
                            if not selected:
                                pred = np.full(
                                    len(test),
                                    np.mean(dataset.y_train)
                                    if task == "regression"
                                    else np.unique(dataset.y_train, return_counts=True)[0][
                                        np.argmax(np.unique(dataset.y_train, return_counts=True)[1])
                                    ],
                                )
                            elif (
                                task == "classification"
                                and len(np.unique(dataset.y_train[selected])) < 2
                            ):
                                pred = np.full(len(test), dataset.y_train[selected][0])
                            else:
                                model = (
                                    Ridge(alpha=1.0)
                                    if task == "regression"
                                    else LogisticRegression(max_iter=500, random_state=seed)
                                )
                                model.fit(seller[selected], dataset.y_train[selected])
                                pred = model.predict(test)
                            if task == "regression":
                                raw_error = float(np.mean((pred - dataset.y_test) ** 2))
                                utility = 1 / (
                                    1 + raw_error / max(float(np.var(dataset.y_train)), 1e-12)
                                )
                            else:
                                utility = float(np.mean(pred == dataset.y_test))
                                raw_error = 1 - utility
                            rows.append(
                                dict(
                                    **row,
                                    status="completed",
                                    selected_indices=selected,
                                    payments={str(i): float(costs[i]) for i in selected},
                                    total_payment=payment,
                                    budget_feasible=feasible,
                                    posted_price_ir=True,
                                    test_utility=utility,
                                    test_error=raw_error,
                                    utility_unit="1/(1+MSE/train_variance)"
                                    if task == "regression"
                                    else "accuracy",
                                    selection_seconds=selection_seconds,
                                    evaluator_fit_seconds=time.perf_counter() - fit_started,
                                )
                            )
                        except Exception as exc:
                            rows.append(
                                dict(**row, status="failed", reason=f"{type(exc).__name__}: {exc}")
                            )
    for name, payload in [("protocol.json", protocol), ("task_inventory.json", inventory)]:
        (output / name).write_text(json.dumps(payload, sort_keys=True, indent=2) + "\n")
    with (output / "outcomes.jsonl").open("w") as f:
        for row in rows:
            f.write(json.dumps(row, sort_keys=True) + "\n")
    from collections import Counter

    result = dict(
        task_count=len(inventory),
        dataset_family_count=len({r["family"] for r in inventory}),
        outcome_count=len(rows),
        status_counts=dict(Counter(r["status"] for r in rows)),
        source_backed_policies=2,
        optional_framework_warmup_seconds=warmup,
        method_count=len(settings["methods"]),
        selection_information=settings["selection_information"],
        claim_scope=settings["scope"],
    )
    (output / "summary.json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    parity = external_core_parity(output / "external_core_parity.json")
    if not parity["passed"]:
        raise ValueError("DAVED external core mismatch")
    seal_artifacts(
        output,
        [
            Path(__file__),
            root / "benchmark/configs/resource_completion.yaml",
            root / "benchmark/src/datamechbench/_vendor/daved/frank_wolfe.py",
        ],
    )
    return result
