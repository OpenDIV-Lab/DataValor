"""Refit predictors from raw purchased rows only on the nested purchase panel."""

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import mean

import numpy as np
from datamechbench.direct_market_transfer import OPENML_FILES
from datamechbench.feature_market_analysis import hierarchical_mean
from independent_holdout import ROOT, sha256
from scipy.io import arff
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler
from transfer_panel import choose


def compute(job):
    base, family, seed, plans = job
    number = int(family.split("-")[1])
    if number in OPENML_FILES:
        file, target = OPENML_FILES[number]
        path = ROOT / "benchmark/data/heldout/raw/openml" / file
    else:
        source = ROOT / "benchmark/data/fresh_confirmation"
        path = source / f"{number}.arff"
        target = json.loads((source / f"{number}.metadata.json").read_text())[
            "data_set_description"
        ]["default_target_attribute"]
    data, _ = arff.loadarff(path)
    indices, _ = train_test_split(
        np.arange(len(data)), train_size=1920, stratify=data[target], random_state=seed
    )
    data = data[np.sort(indices)]
    result = []
    fits = 0
    for model in ("logistic", "forest"):
        bank = f"{family}--s{seed}--feature_cluster--{model}"
        g = json.loads((base / "selection/games" / (bank + ".json")).read_text())
        if sha256(path) != g["source_hash"]:
            raise ValueError("source drift")
        test = g["test_indices"]
        cache = {}
        for r in plans:
            if r["bank_id"] != bank:
                continue
            masks, _ = choose(r, g)
            row = dict(r)
            for rule, m in masks.items():
                if m not in cache:
                    ids = [
                        g["train_indices"][i]
                        for j, o in enumerate(g["owner_ids"])
                        if m >> j & 1
                        for i in g["owner_rows"][o]
                    ]
                    if not ids or set(ids) & set(test):
                        raise ValueError("invalid purchase")
                    y = data[target][ids]
                    if len(np.unique(y)) == 1:
                        pred = np.repeat(y[:1], len(test))
                    else:
                        columns = []
                        for col in data.dtype.names:
                            if col == target:
                                continue
                            x = data[col][ids + test]
                            train = x[: len(ids)]
                            if x.dtype.kind in "iuf":
                                v = train[np.isfinite(train)]
                                columns.append(
                                    np.where(np.isfinite(x), x, np.median(v) if v.size else 0)
                                )
                            else:
                                columns.extend(x == k for k in np.unique(train))
                        matrix = np.column_stack(columns)
                        scale = StandardScaler().fit(matrix[: len(ids)])
                        estimator = (
                            LogisticRegression(max_iter=2000, random_state=seed)
                            if model == "logistic"
                            else RandomForestClassifier(
                                n_estimators=32, max_depth=6, random_state=seed, n_jobs=1
                            )
                        )
                        estimator.fit(scale.transform(matrix[: len(ids)]), y.astype(str))
                        pred = estimator.predict(scale.transform(matrix[len(ids) :]))
                        fits += 1
                    cache[m] = 100 * float(
                        np.mean(pred.astype(str) == data[target][test].astype(str))
                    )
                row[rule] = cache[m]
            result.append(row)
    return result, fits


def main(root):
    summary = {}
    with ProcessPoolExecutor(max_workers=12) as pool:
        for folder in ["nested_288", "nested_576", "transfer_1920"]:
            base = root / folder
            jobs = {}
            for line in (base / "selection/plans.jsonl").read_text().splitlines():
                r = json.loads(line)
                if r["partition"] == "feature_cluster" and float(r["budget_ratio"]) == 0.15:
                    jobs.setdefault((r["dataset_family"], r["split_seed"]), []).append(r)
            rows = []
            count = 0
            for group, fits in pool.map(compute, [(base, *k, v) for k, v in jobs.items()]):
                rows.extend(group)
                count += fits
            if len(rows) != 1152:
                raise ValueError("incomplete study")
            summary[folder] = {
                k: mean(hierarchical_mean(rows, k).values())
                for k in ["cheap", "density", "cover", "volume"]
            }
            summary[folder]["fits"] = count
    return summary


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1])), indent=2))
