"""Screen two posted-price adapters on the seller-count panel."""

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
from pathlib import Path
from statistics import mean

import numpy as np
import yaml
from datamechbench.feature_market_analysis import hierarchical_mean
from datamechbench.market_contract import payment_totals
from datamechbench.models import ProcurementInput
from datamechbench.runner import build_registry
from delivery_resolution import switch_rate
from independent_holdout import ROOT, load_family
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.preprocessing import StandardScaler


def job(args):
    family, seed, config, profiles = args
    ds, _, _ = load_family(family, dict(config, split_seed=seed), ROOT)
    scale = StandardScaler().fit(ds.x_train)
    train, valid, test = [scale.transform(a) for a in (ds.x_train, ds.x_validation, ds.x_test)]
    pca = PCA(n_components=min(16, train.shape[1]), svd_solver="full").fit(train)
    x = pca.transform(train)
    rows = []
    registry = build_registry()
    for n in [8, 16, 32, 64, 128]:
        labels = KMeans(n_clusters=n, n_init=10, random_state=seed).fit_predict(x)
        counts = np.bincount(labels, minlength=n)
        if not counts.min():
            raise ValueError("empty seller")
        for profile in profiles:
            prices = sorted(map(Decimal, profile["reported_costs"].values())) * (n // 8)
            prices = [prices[j] for j in np.random.default_rng(92401).permutation(n)]
            owners = tuple(f"o{i}" for i in range(n))
            costs = dict(zip(owners, prices, strict=True))
            values = dict(zip(owners, map(float, counts), strict=True))
            for b in (15, 35, 65):
                budget = sum(prices) * b / 100
                c = ProcurementInput(
                    owners, costs, budget, lambda ids: sum(values[o] for o in ids), values
                )
                for method in ("uniform_posted_offer", "value_scaled_posted_offer"):
                    result = registry.create(method).allocate(c, 13)
                    _, paid = payment_totals(result)
                    total = sum(paid.values(), Decimal(0))
                    asks = sum((costs[o] for o in paid), Decimal(0))
                    if (
                        set(paid) != set(result.selected_ids)
                        or total > budget
                        or any(v < costs[o] for o, v in paid.items())
                    ):
                        raise ValueError("invalid receipt")
                    scale = Decimal("1.10")
                    d = sum(
                        (v >= scale * costs[o]) != (total >= scale * asks) for o, v in paid.items()
                    )
                    rows.append(
                        dict(
                            dataset_family=family,
                            seed=seed,
                            n=n,
                            platform=profile["platform"],
                            price_mode=profile["price_mode"],
                            method=method,
                            budget=b,
                            sellers=len(paid),
                            d=d,
                            pair=100 * switch_rate(n, d, 2),
                            quarter=100 * switch_rate(n, d, n // 4),
                            receipts={o: str(v) for o, v in paid.items()},
                            costs=list(map(str, prices)),
                        )
                    )
    return rows


def run(base, out):
    config = yaml.safe_load((base / "frozen_protocol.yaml").read_text())
    profiles = json.loads((base / "price_profiles.json").read_text())
    jobs = [
        (f, s, config, profiles) for f in config["dataset_families"] for s in config["split_seeds"]
    ]
    with ProcessPoolExecutor(max_workers=12) as pool:
        rows = [r for group in pool.map(job, jobs) for r in group]
    if len(rows) != 4320:
        raise ValueError(len(rows))
    out.write_text("".join(json.dumps(r) + "\n" for r in rows))
    groups = {}
    for r in rows:
        groups.setdefault(f"{r['method']}-{r['budget']}-{r['n']}", []).append(r)
    return {
        k: {m: mean(hierarchical_mean(v, m).values()) for m in ("pair", "quarter", "sellers")}
        for k, v in groups.items()
    }


if __name__ == "__main__":
    print(json.dumps(run(*map(Path, sys.argv[1:])), indent=2))
