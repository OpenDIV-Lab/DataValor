"""Rebuild the row-replication panel. Coalition labels and test rows stay local."""

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from datamechbench.data import OwnerDataset
from datamechbench.models import ValuationCase
from datamechbench.runner import build_registry
from independent_games import load
from sklearn.decomposition import PCA
from sklearn.metrics.pairwise import euclidean_distances
from sklearn.preprocessing import StandardScaler

SELLERS = tuple(f"o{i}" for i in range(6))
METHODS = ["banzhaf_exact", "shapley_exact", "robust_volume_shapley", "volume_shapley"]


def compute(job):
    k, r, raw, seed, u = job
    x, y = load(raw / (k + ".zip"), r)
    idx = np.random.default_rng(seed).permutation(len(y))[:480]
    n = len(idx)
    a, b = 3 * n // 5, 4 * n // 5
    train = pd.get_dummies(x.iloc[idx[:a]], dtype=float)
    val = pd.get_dummies(x.iloc[idx[a:b]], dtype=float).reindex(
        columns=train.columns, fill_value=0.0
    )
    tx = train.to_numpy(dtype=float)
    vx = val.to_numpy(dtype=float)
    scaler = StandardScaler().fit(tx)
    order = np.argsort(
        euclidean_distances(scaler.transform(vx), scaler.transform(tx)), axis=1, kind="stable"
    )
    # Freeze the representation before duplication. Rounding avoids artificial
    # grid boundary crossings from sub-ulp differences in repeated PCA rows.
    projection = PCA(n_components=min(6, tx.shape[1]), svd_solver="full")
    projection.fit(scaler.transform(tx))
    fixed = projection.transform(scaler.transform(tx)).round(7)
    projected_val = projection.transform(scaler.transform(vx)).round(7)
    labels = y[idx]
    registry = build_registry()
    rows = {}
    for i, factor in [(-1, 1)] + [(i, f) for i in range(6) for f in [2, 4]]:
        count = np.where(np.arange(a) % 6 == i, factor, 1)
        tr = np.repeat(np.arange(a), count)
        own = {o: tuple(np.flatnonzero(tr % 6 == j).tolist()) for j, o in enumerate(SELLERS)}
        data = OwnerDataset(
            k,
            x.shape,
            idx[tr],
            idx[a:b],
            idx[:0],
            fixed[tr],
            labels[tr],
            projected_val,
            labels[a:b],
            fixed[:0],
            labels[:0],
            own,
            {},
        )
        # Fixed preprocessing. Repeat identical neighbors at their original distance.
        near = np.repeat(order.ravel(), count[order].ravel()).reshape(b - a, -1)
        utility = [u[0]]
        for m in range(1, 64):
            hits = near[((m >> (near % 6)) & 1).astype(bool)].reshape(b - a, -1)[:, :3]
            pred = np.array([np.bincount(row).argmax() for row in labels[hits]])
            utility.append(float((pred == labels[a:b]).mean()))
        if factor == 1 and utility != u:
            raise ValueError("validation drift " + k)
        case = ValuationCase(
            k,
            SELLERS,
            lambda ids: utility[sum(1 << int(o[1:]) for o in ids)],
            "owner_game",
            metadata={"owner_dataset": data},
        )
        results = {}
        for name in METHODS:
            params = {"standardize": False, "pca_components": 0} if "volume" in name else {}
            scores = registry.create(name, params).evaluate(case.public, seed).scores
            if not np.isfinite(list(scores.values())).all():
                raise ValueError("invalid score")
            results[name] = [float(scores[o]) for o in SELLERS]
        rows[f"{i}/{factor}"] = results
    return f"{k}-{seed}", rows


def main(root, raw):
    folder = root / "audit_v1"
    src = json.loads((folder / "uci_receipt.json").read_text())["included"]
    u = json.loads((folder / "uci_games.json").read_text())
    seeds = json.loads((folder / "independent_plan.json").read_text())["seeds"]
    jobs = [(k, r, raw, s, u[f"{k}-{s}"]["validation"]) for k, r in src.items() for s in seeds]
    with ProcessPoolExecutor(max_workers=6) as pool:
        results = dict(pool.map(compute, jobs))
    path = folder / "row_scores.json"
    if "--verify" in sys.argv:
        ref = json.loads(path.read_text())
        for key, attacks in results.items():
            for attack, v in attacks.items():
                for name, z in v.items():
                    y = ref[key][attack][name]
                    if not np.allclose(y, z, atol=1e-10, rtol=1e-9) or not np.array_equal(
                        np.argsort(y, kind="stable"), np.argsort(z, kind="stable")
                    ):
                        raise ValueError((key, attack, name))
    else:
        path.write_text(json.dumps(results, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
