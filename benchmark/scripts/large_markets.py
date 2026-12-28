"""No subset enumeration: compare scalable buyers as the seller count grows."""

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
from pathlib import Path
from statistics import mean

import numpy as np
import yaml
from datamechbench.feature_market_analysis import hierarchical_mean
from independent_holdout import ROOT, load_family
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import pairwise_distances
from sklearn.preprocessing import StandardScaler


def buy(method, counts, prices, budget, sim):
    remaining = budget
    selected = []
    best = np.zeros(sim.shape[1])
    while True:
        eligible = [i for i, p in enumerate(prices) if p <= remaining and i not in selected]
        if not eligible:
            break
        if method == "coverage":
            scores = np.maximum(sim[eligible] - best, 0).mean(axis=1)
            j = max(
                range(len(eligible)),
                key=lambda j: (scores[j] / float(prices[eligible[j]]), scores[j]),
            )
            if scores[j] <= 0:
                break
            i = eligible[j]
            best = np.maximum(best, sim[i])
        elif method == "density":
            i = max(eligible, key=lambda i: Decimal(int(counts[i])) / prices[i])
        elif method == "price":
            i = min(eligible, key=prices.__getitem__)
        else:
            raise ValueError(method)
        selected.append(i)
        remaining -= prices[i]
    return sorted(selected)


def job(args):
    family, seed, config, profiles = args
    ds, _, _ = load_family(family, dict(config, split_seed=seed), ROOT)
    scale = StandardScaler().fit(ds.x_train)
    train, valid, test = [scale.transform(a) for a in (ds.x_train, ds.x_validation, ds.x_test)]
    pca = PCA(n_components=min(16, train.shape[1]), svd_solver="full").fit(train)
    x = pca.transform(train)
    distance = pairwise_distances(x, pca.transform(valid))
    sim = np.exp(-0.5 * (distance / np.median(distance)) ** 2)
    rows = []
    for n in [8, 16, 32, 64, 128]:
        labels = KMeans(n_clusters=n, n_init=10, random_state=seed).fit_predict(x)
        counts = np.bincount(labels, minlength=n)
        if not counts.min():
            raise ValueError("empty seller")
        matrix = np.stack([sim[labels == i].max(axis=0) for i in range(n)])
        for profile in profiles:
            prices = sorted(map(Decimal, profile["reported_costs"].values())) * (n // 8)
            prices = [prices[j] for j in np.random.default_rng(92401).permutation(n)]
            budget = sum(prices) * Decimal(".15")
            for method in ["price", "density", "coverage"]:
                ids = buy(method, counts, prices, budget, matrix)
                paid = sum(prices[j] for j in ids)
                if not ids or paid > budget:
                    raise ValueError("invalid purchase")
                rows.append(
                    dict(
                        dataset_family=family,
                        seed=seed,
                        n=n,
                        platform=profile["platform"],
                        price_mode=profile["price_mode"],
                        method=method,
                        selected=ids,
                        spend=float(paid / budget),
                        indices=np.flatnonzero(np.isin(labels, ids)).tolist(),
                    )
                )
    cache = {}
    for row in rows:
        ids = row.pop("indices")
        key = tuple(ids)
        if key not in cache:
            y = ds.y_train[ids]
            if len(np.unique(y)) == 1:
                cache[key] = [float(np.mean(ds.y_test == y[0]))] * 2
            else:
                cache[key] = [
                    float(model.fit(train[ids], y).score(test, ds.y_test))
                    for model in (
                        LogisticRegression(max_iter=2000, random_state=seed),
                        RandomForestClassifier(
                            n_estimators=32, max_depth=6, random_state=seed, n_jobs=1
                        ),
                    )
                ]
        row["accuracy"] = 100 * mean(cache[key])
        row["predictors"] = cache[key]
    return rows


def run(base, out):
    config = yaml.safe_load((base / "frozen_protocol.yaml").read_text())
    profiles = json.loads((base / "price_profiles.json").read_text())
    jobs = [
        (f, s, config, profiles) for f in config["dataset_families"] for s in config["split_seeds"]
    ]
    with ProcessPoolExecutor(max_workers=18) as pool:
        rows = [r for group in pool.map(job, jobs) for r in group]
    if len(rows) != 2160:
        raise ValueError(len(rows))
    out.write_text("".join(json.dumps(r) + "\n" for r in rows))
    result = {}
    for n in [8, 16, 32, 64, 128]:
        group = {}
        by = {}
        for method in ["price", "density", "coverage"]:
            rr = [r for r in rows if r["n"] == n and r["method"] == method]
            by[method] = hierarchical_mean(rr, "accuracy")
            group[method] = mean(by[method].values())
            group[method + "_spend"] = 100 * mean(hierarchical_mean(rr, "spend").values())
        diff = [v - by["density"][k] for k, v in sorted(by["coverage"].items())]
        group["gap"] = mean(diff)
        group["interval"] = np.quantile(
            np.random.default_rng(74519).choice(diff, size=(10000, 6)).mean(axis=1), [0.025, 0.975]
        ).tolist()
        result[n] = group
    return result


if __name__ == "__main__":
    print(json.dumps(run(Path(sys.argv[1]), Path(sys.argv[2])), indent=2))
