"""Data-backed coverage scaling with independently bounded HiGHS references."""

from __future__ import annotations

import itertools
import json
import time
import tracemalloc
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import bmat, csr_matrix, eye
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .models import ProcurementInput
from .outcomes import serialize_outcome
from .registry import validate_output
from .runner import build_registry
from .task_games import load_task, owner_partition


@dataclass
class CoverageGame:
    owner_ids: tuple[str, ...]
    validation: np.ndarray
    test: np.ndarray

    def utility(self, selected, use_test=False):
        matrix = self.test if use_test else self.validation
        indices = [self.owner_ids.index(o) for o in set(selected)]
        return float(np.any(matrix[indices], axis=0).mean()) if indices else 0.0


def coverage_reference(matrix, costs, budget, seconds=5.0):
    """Maximum coverage MILP. y_j <= sum_i coverage_ij*x_i; one cost budget.

    The minimization solver's dual bound is negated to obtain a maximization
    upper bound. A timeout never turns an incumbent into a certified optimum.
    """
    matrix = np.asarray(matrix, dtype=bool)
    costs = np.asarray(costs, dtype=float)
    n, m = matrix.shape
    if (
        len(costs) != n
        or m == 0
        or not np.all(np.isfinite(costs))
        or np.any(costs <= 0)
        or not np.isfinite(budget)
        or budget < 0
    ):
        raise ValueError("finite positive costs and nonempty coverage are required")
    objective = np.r_[np.zeros(n), -np.ones(m) / m]
    constraints = bmat(
        [
            [csr_matrix(costs.reshape(1, -1)), csr_matrix((1, m))],
            [-csr_matrix(matrix.T, dtype=float), eye(m, format="csr")],
        ],
        format="csc",
    )
    started = time.perf_counter()
    result = milp(
        objective,
        integrality=np.ones(n + m),
        bounds=Bounds(0, 1),
        constraints=LinearConstraint(constraints, -np.inf, np.r_[budget, np.zeros(m)]),
        options={"time_limit": float(seconds), "mip_rel_gap": 0.0},
    )
    selected = np.flatnonzero(result.x[:n] > 0.5).tolist() if result.x is not None else []
    if sum(costs[selected]) > budget + 1e-7:
        raise ValueError("solver incumbent exceeds budget")
    lower = float(np.any(matrix[selected], axis=0).mean()) if selected else 0.0
    dual = getattr(result, "mip_dual_bound", None)
    upper = min(1.0, max(lower, -float(dual))) if dual is not None and np.isfinite(dual) else 1.0
    return dict(
        selected_indices=selected,
        lower_bound=lower,
        upper_bound=upper,
        certified_optimal=upper - lower < 1e-8,
        status=int(result.status),
        absolute_gap=upper - lower,
        seconds=time.perf_counter() - started,
        solver="scipy.optimize.milp / HiGHS",
    )


def build_coverage(dataset, owner_count):
    started = time.perf_counter()
    partition = owner_partition(dataset.y_train, owner_count, "iid", dataset.split_seed)
    matrices = [[], []]
    fits = 0
    values, counts = np.unique(dataset.y_train, return_counts=True)
    majority = values[np.argmax(counts)]
    for rows in partition.values():
        if len(np.unique(dataset.y_train[list(rows)])) < 2:
            predictions = [
                np.full(len(y), majority) for y in (dataset.y_validation, dataset.y_test)
            ]
        else:
            model = make_pipeline(
                StandardScaler(), LogisticRegression(max_iter=300, random_state=dataset.split_seed)
            )
            model.fit(dataset.x_train[list(rows)], dataset.y_train[list(rows)])
            fits += 1
            predictions = [model.predict(x) for x in (dataset.x_validation, dataset.x_test)]
        for index, (pred, y) in enumerate(
            zip(predictions, (dataset.y_validation, dataset.y_test), strict=True)
        ):
            matrices[index].append(pred == y)
    game = CoverageGame(tuple(partition), *[np.asarray(m, dtype=bool) for m in matrices])
    return game, dict(
        owner_rows=partition,
        model_fits=fits,
        cold_seconds=time.perf_counter() - started,
        matrix_bytes=game.validation.nbytes + game.test.nbytes,
    )


def run_scale_study(protocol, root: Path, output: Path, pilot=False):
    if output.exists() and any(output.iterdir()):
        raise ValueError("output must be empty")
    output.mkdir(parents=True, exist_ok=True)
    (output / "games").mkdir()
    settings = protocol["scale"]
    suite = json.loads((root / "benchmark/outputs/cross_task_market_v1/protocol.json").read_text())
    methods = suite["methods"]
    registry = build_registry()
    rows = []
    cases = []
    inventory = []
    duplicate_caps = []
    profiles = json.loads(
        (root / "benchmark/data/market_calibration/dadada_price_profiles.json").read_text()
    )
    price_source = next(
        c for c in profiles["cohorts"] if c["cohort_id"] == "aws-data-exchange--subscription"
    )
    observed = sorted(map(float, price_source["reported_costs"].values()))
    families = settings["datasets"][:1] if pilot else settings["datasets"]
    for family in families:
        seen_shapes = set()
        caps = settings["row_caps"][:1] if pilot else settings["row_caps"]
        if "bank-marketing" in family and not pilot:
            caps = [*caps, settings["bank_extra_row_cap"]]
        for cap in caps:
            dataset, _, source_hash = load_task(family, settings["split_seed"], cap, root)
            shape = (len(dataset.y_train), len(dataset.y_validation), len(dataset.y_test))
            if shape in seen_shapes:
                duplicate_caps.append(
                    dict(family=family, requested_rows=cap, actual_split_sizes=shape)
                )
                continue
            seen_shapes.add(shape)
            for count in settings["owner_counts"][:1] if pilot else settings["owner_counts"]:
                game, build = build_coverage(dataset, count)
                identity = f"{family}-r{cap}-n{count}"
                costs = np.quantile(observed, (np.arange(count) + 0.5) / count)
                np.random.default_rng(541).shuffle(costs)
                np.savez_compressed(
                    output / "games" / f"{identity}.npz",
                    validation=game.validation,
                    test=game.test,
                    costs=costs,
                )
                inventory.append(
                    dict(
                        game_id=identity,
                        family=family,
                        requested_rows=cap,
                        actual_train_rows=len(dataset.y_train),
                        validation_rows=len(dataset.y_validation),
                        test_rows=len(dataset.y_test),
                        owners=count,
                        source_sha256=source_hash,
                        train_indices=dataset.train_indices.tolist(),
                        validation_indices=dataset.validation_indices.tolist(),
                        test_indices=dataset.test_indices.tolist(),
                        **build,
                    )
                )
                for ratio in settings["budget_ratios"]:
                    budget = float(costs.sum() * ratio)
                    case_id = f"{identity}-b{ratio}"
                    reference = coverage_reference(
                        game.validation, costs, budget, settings["milp_seconds"]
                    )
                    if count <= 8:
                        brute = max(
                            game.utility([game.owner_ids[i] for i in s])
                            for size in range(count + 1)
                            for s in itertools.combinations(range(count), size)
                            if sum(costs[list(s)]) <= budget + 1e-9
                        )
                        if (
                            not reference["lower_bound"] - 1e-8
                            <= brute
                            <= reference["upper_bound"] + 1e-8
                        ):
                            raise ValueError("MILP/exhaustive disagreement")
                        reference["exhaustive_optimum"] = brute
                    cases.append(
                        dict(
                            case_id=case_id,
                            game_id=identity,
                            budget=budget,
                            budget_ratio=ratio,
                            reference=reference,
                        )
                    )
                    public = ProcurementInput(
                        game.owner_ids,
                        dict(
                            zip(game.owner_ids, map(lambda x: Decimal(str(x)), costs), strict=True)
                        ),
                        Decimal(str(budget)),
                        game.utility,
                        {o: game.utility((o,)) for o in game.owner_ids},
                    )
                    for method_id in methods:
                        spec = registry.create(method_id).spec
                        seeds = settings["seeds"] if spec.stochastic else settings["seeds"][:1]
                        for seed in seeds:
                            row = dict(
                                case_id=case_id,
                                game_id=identity,
                                family=family,
                                requested_rows=cap,
                                owners=count,
                                budget_ratio=ratio,
                                method_id=method_id,
                                seed=seed,
                                query_cap=settings["query_cap"],
                            )
                            if (
                                count > settings["exact_method_owner_limit"]
                                and method_id in settings["exact_only_methods"]
                            ):
                                rows.append(
                                    dict(
                                        **row,
                                        status="size_excluded",
                                        reason="exponential_reference_implementation",
                                        outcome=None,
                                    )
                                )
                                continue
                            calls = 0

                            def counted(selected):
                                nonlocal calls
                                calls += 1
                                if calls > settings["query_cap"]:
                                    raise RuntimeError("utility query cap exhausted")
                                return game.utility(selected)

                            started = time.perf_counter()
                            tracemalloc.start()
                            try:
                                outcome = registry.create(method_id).allocate(
                                    replace(public, utility=counted), seed
                                )
                                validate_output(spec, public, outcome)
                                elapsed = time.perf_counter() - started
                                _, peak = tracemalloc.get_traced_memory()
                                amounts = {
                                    o: sum(
                                        float(p.amount) for p in outcome.payments if p.payee_id == o
                                    )
                                    for o in outcome.selected_ids
                                }
                                payments = sum(float(p.amount) for p in outcome.payments)
                                complete = all(
                                    any(p.payee_id == o for p in outcome.payments)
                                    for o in outcome.selected_ids
                                )
                                ir = all(
                                    amounts[o] + 1e-8 >= float(public.reported_costs[o])
                                    for o in outcome.selected_ids
                                )
                                feasible = payments <= budget + 1e-8
                                value = game.utility(outcome.selected_ids)
                                qualified = complete and ir and feasible
                                rows.append(
                                    dict(
                                        **row,
                                        status="completed",
                                        outcome=serialize_outcome("procurement", outcome),
                                        utility=value,
                                        test_coverage=game.utility(outcome.selected_ids, True),
                                        payment=payments,
                                        payment_complete=complete,
                                        seller_ir=ir,
                                        budget_feasible=feasible,
                                        qualified=qualified,
                                        certified_ratio_lower=value / reference["upper_bound"]
                                        if reference["upper_bound"] > 0 and qualified
                                        else None,
                                        certified_ratio_upper=min(
                                            1.0, value / reference["lower_bound"]
                                        )
                                        if reference["lower_bound"] > 0 and qualified
                                        else None,
                                        method_query_calls=calls,
                                        seconds=elapsed,
                                        tracemalloc_peak_bytes=peak,
                                    )
                                )
                            except Exception as exc:
                                rows.append(
                                    dict(
                                        **row,
                                        status="query_exhausted"
                                        if "utility query cap" in str(exc)
                                        else "failed",
                                        reason=f"{type(exc).__name__}: {exc}",
                                        outcome=None,
                                        method_query_calls=calls,
                                        seconds=time.perf_counter() - started,
                                        tracemalloc_peak_bytes=tracemalloc.get_traced_memory()[1],
                                    )
                                )
                            finally:
                                tracemalloc.stop()
    for name, payload in [
        ("protocol.json", protocol),
        ("task_inventory.json", inventory),
        ("cases.json", cases),
    ]:
        (output / name).write_text(json.dumps(payload, sort_keys=True, indent=2) + "\n")
    with (output / "outcomes.jsonl").open("w") as f:
        for row in rows:
            f.write(json.dumps(row, sort_keys=True) + "\n")
    from collections import Counter

    result = dict(
        game_count=len(inventory),
        case_count=len(cases),
        outcome_count=len(rows),
        status_counts=dict(Counter(r["status"] for r in rows)),
        max_owners=max(r["owners"] for r in inventory),
        max_train_rows=max(r["actual_train_rows"] for r in inventory),
        certified_references=sum(c["reference"]["certified_optimal"] for c in cases),
        reference_count=len(cases),
        cold_model_fits=sum(r["model_fits"] for r in inventory),
        cold_model_seconds=sum(r["cold_seconds"] for r in inventory),
        duplicate_requested_caps_removed=duplicate_caps,
        claim_scope=settings["scope"],
        memory_scope="Per-method tracemalloc peak plus separately reported persistent coverage matrix bytes; not process RSS.",
    )
    (output / "summary.json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    from .resource_artifacts import seal_artifacts

    seal_artifacts(output, [Path(__file__), root / "benchmark/configs/resource_completion.yaml"])
    return result
