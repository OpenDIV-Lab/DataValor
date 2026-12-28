"""Generalized proportional share at 8 and 16 sellers on matched classification splits."""

import json
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
from functools import lru_cache
from itertools import combinations
from pathlib import Path
from statistics import mean

import numpy as np
import yaml
from datamechbench.feature_market_analysis import hierarchical_mean
from datamechbench.market_contract import payment_totals
from datamechbench.models import ProcurementInput
from datamechbench.runner import build_registry
from independent_holdout import ROOT, fit_subset_bank, load_family
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.metrics import pairwise_distances
from sklearn.preprocessing import StandardScaler


def job(args):
    family, seed, config, profiles, base = args
    ds, _, _ = load_family(family, dict(config, split_seed=seed), ROOT)
    scale = StandardScaler().fit(ds.x_train)
    train = scale.transform(ds.x_train)
    pca = PCA(n_components=min(16, train.shape[1]), svd_solver="full").fit(train)
    x = pca.transform(train)
    dist = pairwise_distances(x, pca.transform(scale.transform(ds.x_validation[:96])))
    sim = np.exp(-0.5 * (dist / max(float(np.median(dist)), 1e-12)) ** 2)
    method = build_registry().create("generalized_proportional_share")
    rows = []
    for n in (8, 16):
        labels = KMeans(n_clusters=n, random_state=seed, n_init=10).fit_predict(x)
        owners = tuple(f"o{i}" for i in range(n))
        groups = {o: np.flatnonzero(labels == j).tolist() for j, o in enumerate(owners)}
        coverage = np.stack([sim[ids].max(axis=0) for ids in groups.values()])

        @lru_cache(None)
        def utility(ids, coverage=coverage):
            return float(coverage[[int(o[1:]) for o in ids]].max(axis=0).mean()) if ids else 0.0

        selected = []
        all_masks = set()
        for p in profiles:
            vector = sorted(map(Decimal, p["reported_costs"].values())) * (n // 8)
            prices = [
                vector[j] for j in np.random.default_rng(config["permutation_seed"]).permutation(n)
            ]
            budget = sum(prices) * Decimal("0.35")
            case = ProcurementInput(
                owners,
                dict(zip(owners, prices, strict=True)),
                budget,
                utility,
                {o: utility((o,)) for o in owners},
            )
            allocation = method.allocate(case, 13)
            _, paid = payment_totals(allocation)
            spend = sum(paid.values(), Decimal(0))
            if (
                spend > budget
                or set(allocation.selected_ids) != set(paid)
                or any(v < prices[int(o[1:])] for o, v in paid.items())
            ):
                raise ValueError("receipt error")
            asks = sum((prices[int(o[1:])] for o in paid), Decimal(0))
            m = sum(1 << int(o[1:]) for o in paid)
            for mode in ("equal", "ranked"):
                order = sorted(range(n), key=lambda i: (prices[i], i))
                original = proportional = 0
                for o, v in paid.items():
                    j = int(o[1:])
                    factor = Decimal("1.1") * (
                        1 - Decimal(order.index(j)) / (10 * (n - 1)) if mode == "ranked" else 1
                    )
                    original |= int(v >= factor * prices[j]) << j
                    proportional |= int(spend >= factor * asks) << j
                pairs = Counter()
                for a, b in combinations(range(n), 2):
                    rest = m & ~((1 << a) | (1 << b))
                    pairs[rest | original, rest | proportional] += 1
                for a, b in pairs:
                    all_masks.update([a, b])
                selected.append((p, mode, paid, prices, pairs))
        masks = all_masks - {0}
        scores = {0: 1 / len(np.unique(ds.y_train))}
        fits = 0
        for model in ("forest", "logistic"):
            _, pred, stat = fit_subset_bank(
                ds.x_train,
                ds.y_train,
                ds.x_validation,
                ds.y_validation,
                ds.x_test,
                groups,
                model,
                seed,
                config,
                requested=masks,
            )
            fits += stat["model_fits"]
            if n == 8:
                ref = json.loads(
                    (
                        base / f"evaluation/games/{family}--s{seed}--feature_cluster--{model}.json"
                    ).read_text()
                )["test_utility"]
            for m in masks:
                val = float(np.mean(pred[m] == ds.y_test))
                if n == 8 and abs(val - ref[m]) > 1e-10:
                    raise ValueError("reference disagreement")
                scores[m] = scores.get(m, 0) + val / 2
        for p, mode, paid, prices, pairs in selected:
            rows.append(
                dict(
                    dataset_family=family,
                    seed=seed,
                    n=n,
                    platform=p["platform"],
                    price_mode=p["price_mode"],
                    mode=mode,
                    switch=100
                    * sum(v for (a, b), v in pairs.items() if a != b)
                    / sum(pairs.values()),
                    gap=100
                    * sum(v * (scores[a] - scores[b]) for (a, b), v in pairs.items())
                    / sum(pairs.values()),
                    fits=fits,
                    queries=len(masks),
                    prices=list(map(str, prices)),
                    receipts={o: str(v) for o, v in paid.items()},
                    counts=[[a, b, v, scores[a], scores[b]] for (a, b), v in pairs.items()],
                )
            )
    return rows


def summarize(records):
    result = {}
    for n in (8, 16):
        for mode in ("equal", "ranked"):
            rows = [r for r in records if r["n"] == n and r["mode"] == mode]
            if len(rows) != 312:
                raise ValueError("missing cases")
            by = hierarchical_mean(rows, "gap")
            src = np.array([by[f] for f in sorted(by)])
            result[f"{n}-{mode}"] = dict(
                gap=mean(by.values()),
                switch=mean(hierarchical_mean(rows, "switch").values()),
                interval=np.quantile(
                    np.random.default_rng(74519).choice(src, size=(10000, len(src))).mean(axis=1),
                    [0.025, 0.975],
                ).tolist(),
                fits=sum({(r["dataset_family"], r["seed"]): r["fits"] for r in rows}.values()),
            )
    return result


if __name__ == "__main__":
    base = Path(sys.argv[1])
    cfg = yaml.safe_load((base / "frozen_protocol.yaml").read_text())
    profiles = json.loads((base / "price_profiles.json").read_text())
    jobs = [
        (f, s, cfg, profiles, base) for f in cfg["dataset_families"] for s in cfg["split_seeds"]
    ]
    with ProcessPoolExecutor(max_workers=12) as pool:
        records = [r for block in pool.map(job, jobs) for r in block]
    Path(sys.argv[2]).write_text("".join(json.dumps(r) + "\n" for r in records))
    print(json.dumps(summarize(records), indent=2))
