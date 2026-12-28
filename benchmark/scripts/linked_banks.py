"""Build small regression utility tables. Disclose only validation to decision code."""

import hashlib
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler


def source(root, name, spec):
    target, fields, kind = spec
    path = root / name / ("data.csv" if name == "danish_data" else name + ".csv")
    data = pd.read_csv(path)
    cols = fields.split()
    if kind == "lag":
        cols = ["lag1", "lag2", "lag3"]
        for j, c in enumerate(cols, 1):
            data[c] = data[target].shift(j)
    if kind == "year":
        data = data.sort_values("year", kind="stable")
    data = data.dropna(subset=cols + [target])
    return (
        data[cols].to_numpy(dtype=float),
        data[target].to_numpy(dtype=float),
        data.year.to_numpy() if kind == "year" else None,
        hashlib.sha256(path.read_bytes()).hexdigest(),
    )


def build(args):
    root, cfg, name, seed = args
    spec = cfg["tasks"][name]
    x, y, years, digest = source(root, name, spec)
    random = np.random.default_rng(seed)
    ids = np.arange(len(y))
    if spec[-1] == "shuffle":
        ids = random.permutation(ids)[: cfg["cap"]]
    if years is not None:
        u = np.unique(years)
        a, b = [int(np.sum(years < u[int(f * len(u))])) for f in (0.6, 0.8)]
    else:
        a, b = int(0.6 * len(ids)), int(0.8 * len(ids))
    train, valid, test = np.split(ids, [a, b])
    order = random.permutation(train)
    own = order[: a // 4]
    pool = order[a // 4 :]
    pool = pool[np.argsort(x[pool, 0], kind="stable")]
    blocks = np.split(pool, [int(len(pool) * f) for f in (0.1, 0.22, 0.37, 0.55, 0.75)])
    assert all(len(block) for block in blocks)
    assert len(set(np.concatenate([own, *blocks, valid, test]))) == sum(
        map(len, [own, *blocks, valid, test])
    )
    x = StandardScaler().fit(x[own]).transform(x)
    variance = float(np.var(y[own]))
    if not variance > 0:
        raise ValueError((name, seed, "constant common target"))
    rows = []
    for model in cfg["models"]:
        scores = [[], [], [], []]
        for m in range(64):
            indices = np.concatenate(
                [own] + [block for j, block in enumerate(blocks) if m >> j & 1]
            )
            estimator = (
                Ridge(alpha=1)
                if model == "ridge"
                else RandomForestRegressor(
                    n_estimators=32, random_state=seed, max_depth=6, n_jobs=1
                )
            )
            estimator.fit(x[indices], y[indices])
            for bank, subset in zip(scores, [valid, test, valid[::2], valid[1::2]], strict=True):
                mse = float(np.mean((estimator.predict(x[subset]) - y[subset]) ** 2))
                bank.append(variance / (variance + mse))
        rows.append(
            dict(
                key=f"{name}-{seed}-{model}",
                source=name,
                seed=seed,
                model=model,
                source_sha256=digest,
                sizes=list(map(len, blocks)),
                split_sizes=list(map(len, [own, valid, test])),
                partition_sha256=hashlib.sha256(
                    json.dumps([s.tolist() for s in [own, *blocks, valid, test]]).encode()
                ).hexdigest(),
                validation=scores[0],
                test=scores[1],
                halves=scores[2:],
            )
        )
    return rows


if __name__ == "__main__":
    root, cfgfile, out = map(Path, sys.argv[1:])
    cfg = json.loads(cfgfile.read_text())
    with ProcessPoolExecutor(max_workers=10) as workers:
        rows = [
            row
            for group in workers.map(
                build, [(root, cfg, f, s) for f in cfg["tasks"] for s in cfg["seeds"]]
            )
            for row in group
        ]
    (out / "halves.json").write_text(
        json.dumps({r["key"]: r.pop("halves") for r in rows}, sort_keys=True) + "\n"
    )
    for name in ["test", "validation"]:
        (out / f"{name}.json").write_text(
            json.dumps(
                {
                    r["key"]: (
                        r["test"] if name == "test" else {k: v for k, v in r.items() if k != "test"}
                    )
                    for r in rows
                },
                sort_keys=True,
            )
            + "\n"
        )
