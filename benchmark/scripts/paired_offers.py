"""Replay joint listing price and volume ranks, with a within-draw randomization control."""

import csv
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.stats import spearmanr


def sample(raw, folder):
    digest = json.loads((folder / "dadada_source_receipt.json").read_text())["data_sha256"]
    if hashlib.sha256(raw.read_bytes()).hexdigest() != digest:
        raise ValueError("listing snapshot")
    cohorts = defaultdict(lambda: defaultdict(list))
    with raw.open(newline="") as f:
        for r in csv.DictReader(f):
            provider = r["provider"].casefold().strip()
            if not provider or provider == "nan" or not r["volume"] or not r["price"]:
                continue
            p, v = float(r["price"]), float(r["volume"])
            if p > 0 and v > 0 and np.isfinite(p + v):
                cohorts[r["platform"] + " / " + r["price_mode"]][provider].append((p, v))
    rng = np.random.default_rng(68120)
    result = {}
    for label, providers in sorted(cohorts.items()):
        if len(providers) < 8:
            continue
        rows = [r for a in providers.values() for r in a]
        draw = []
        for _ in range(39 * 4):
            chosen = rng.choice(sorted(providers), 8, replace=False)
            pairs = [providers[n][rng.integers(len(providers[n]))] for n in chosen]
            pairs.sort(key=lambda pair: pair[1])
            prices = np.asarray([r[0] for r in pairs])
            draw.append((prices / prices.sum()).tolist())
        result[label] = dict(
            providers=len(providers),
            listings=len(rows),
            rho=float(spearmanr(*zip(*rows, strict=True)).statistic),
            draws=draw,
        )
    return result


BITS = 1 << np.arange(8)
MATRIX = ((np.arange(256)[:, None] & BITS) > 0).astype(int)


def decide(g, costs):
    sizes = np.array([len(g["owner_rows"][o]) for o in g["owner_ids"]])
    feasible = costs @ MATRIX.T <= 0.15 + 1e-12
    if (
        not np.all(feasible.any(axis=1))
        or not np.isfinite(costs).all()
        or np.any(costs <= 0)
        or not np.allclose(costs.sum(axis=1), 1)
    ):
        raise ValueError("prices")
    covers = []
    for table in g["feature_tables"].values():
        values = np.where(feasible, np.asarray(table), -np.inf)
        covers.append(np.argmax(values >= values.max(axis=1)[:, None] - 1e-12, axis=1))
    masks = []
    for priorities in [costs, -sizes / costs]:
        chosen = np.zeros(len(costs), dtype=int)
        idx = np.arange(len(costs))
        left = np.full(len(idx), 0.15)
        for j in np.argsort(priorities, axis=1, kind="stable").T:
            take = costs[idx, j] <= left + 1e-12
            chosen += BITS[j] * take
            left -= costs[idx, j] * take
        masks.append(chosen)
    if any(not feasible[np.arange(len(costs)), m].all() for m in covers + masks):
        raise ValueError("overspend")
    return np.stack(covers + masks)


def replay(root, data):
    study = root / "independent_holdout_v1"
    files = sorted((study / "selection/games").glob("*feature_cluster*forest.json"))
    if len(files) != 39:
        raise ValueError("tasks")
    by = defaultdict(list)
    rng = np.random.default_rng(74862)
    for i, f in enumerate(files):
        g = json.loads(f.read_text())
        sizes = np.array([len(g["owner_rows"][o]) for o in g["owner_ids"]])
        for label, cohort in data.items():
            prices = np.asarray(cohort["draws"])[i * 4 : i * 4 + 4]
            if prices.shape != (4, 8):
                raise ValueError("draws")
            # Random owner tie order fixed across all eight cyclic shifts.
            perm = rng.permutation(8)
            order = perm[np.argsort(sizes[perm], kind="stable")]
            costs = np.stack([np.roll(prices, j, axis=1)[:, np.argsort(order)] for j in range(8)])
            masks = decide(g, costs.reshape(-1, 8))
            scores = []
            for model in ("forest", "logistic"):
                file = f.name.replace("forest", model)
                h = json.loads((study / "selection/games" / file).read_text())
                if any(g[k] != h[k] for k in ("owner_rows", "feature_tables", "test_indices")):
                    raise ValueError("different purchases")
                t = np.asarray(
                    json.loads((study / "evaluation/games" / file).read_text())["test_utility"]
                )
                scores.append(100 * t[masks])
            result = np.mean(scores, axis=0).reshape(4, 8, 4)
            by[g["dataset_family"], label].append(
                np.stack([result[:2].mean(axis=0), *result[2:]]).mean(axis=2)
            )
    names = sorted({k for k, label in by})
    if len(names) != 13 or len(data) != 4 or any(len(v) != 3 for v in by.values()):
        raise ValueError("panel")
    x = np.array([[np.mean(by[n, label], axis=0) for n in names] for label in data])
    # Equal platforms, then equal modes.
    platforms = sorted({label.split(" / ")[0] for label in data})
    z = np.mean(
        [x[[label.split(" / ")[0] == p for label in data]].mean(axis=0) for p in platforms], axis=0
    )

    def report(a):
        gap = a[:, 0] - a[:, 2]
        shift = gap[:, 0] - gap.mean(axis=1)
        idx = np.random.default_rng(317).integers(13, size=(10000, 13))

        def summarize(v):
            return dict(
                mean=float(v.mean()),
                ci=np.quantile(v[idx].mean(axis=1), [0.025, 0.975]).tolist(),
                positive=int((v > 1e-10).sum()),
            )

        return dict(
            paired=summarize(gap[:, 0]),
            rotated=summarize(gap.mean(axis=1)),
            difference=summarize(shift),
            cheap=summarize(a[:, 0, 0] - a[:, 1, 0]),
            by_source=dict(zip(names, gap[:, 0].tolist(), strict=True)),
        )

    return dict(
        overall=report(z),
        cohorts={
            label: dict(report(x[j]), **{k: v for k, v in r.items() if k != "draws"})
            for j, (label, r) in enumerate(data.items())
        },
    )


if __name__ == "__main__":
    root = Path(sys.argv[1])
    path = root / "audit_v1"
    output = path / "paired_prices.json"
    if "--raw" in sys.argv:
        d = sample(Path(sys.argv[sys.argv.index("--raw") + 1]), path)
        if "--verify" in sys.argv:
            if d != json.loads(output.read_text()):
                raise ValueError("sampling")
        else:
            output.write_text(json.dumps(d, indent=2) + "\n")
    result = replay(root, json.loads(output.read_text()))
    target = path / "paired_results.json"
    payload = json.dumps(result, indent=2, allow_nan=False) + "\n"
    if "--verify" in sys.argv:
        if target.read_text() != payload:
            raise ValueError("replay")
    else:
        target.write_text(payload)
