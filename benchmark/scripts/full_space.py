"""Replace only coverage geometry, retaining published owner memberships and model banks."""

import json
import sys
from pathlib import Path
from statistics import mean

import numpy as np
import yaml
from sklearn.metrics import pairwise_distances
from sklearn.preprocessing import StandardScaler
from independent_holdout import ROOT, load_family, feature_table, select_masks
from datamechbench.feature_market_analysis import hierarchical_mean


def run(study):
    config = yaml.safe_load((study / "frozen_protocol.yaml").read_text())
    games = {}
    tables = {}
    for p in sorted((study / "selection/games").glob("*.json")):
        g = json.loads(p.read_text())
        games[p.stem] = g
        key = (g["dataset_family"], g["split_seed"], g["partition"])
        if key not in tables:
            ds, _, _ = load_family(key[0], dict(config, split_seed=key[1]), ROOT)
            if ds.dataset_hash != g["dataset_hash"]:
                raise ValueError("dataset drift")
            scaler = StandardScaler().fit(ds.x_train)
            dist = pairwise_distances(
                scaler.transform(ds.x_train), scaler.transform(ds.x_validation[:96])
            )
            tables[key] = {}
            for w in config["design_bandwidth_scales"]:
                sim = np.exp(-0.5 * (dist / (w * max(np.median(dist), 1e-12))) ** 2)
                tables[key][w] = feature_table(
                    np.stack([sim[g["owner_rows"][o]].max(axis=0) for o in g["owner_ids"]])
                )
        g["full"] = tables[key]
    rows = []
    for line in (study / "selection/plans.jsonl").read_text().splitlines():
        r = json.loads(line)
        g = games[r["bank_id"]]
        r["full"] = select_masks(
            g["full"][float(r["width"])], g["validation_utility"], r["costs"], r["budget"], 1e-12
        )["feature_mask"]
        rows.append(r)
    tests = {
        p.stem: json.loads(p.read_text())["test_utility"]
        for p in (study / "evaluation/games").glob("*.json")
    }
    for r in rows:
        t = tests[r["bank_id"]]
        r["delta"] = 100 * (t[r["validation_mask"]] - t[r["full"]])
    result = {}
    for model in config["models"]:
        for budget in config["budget_ratios"]:
            gaps = [
                mean(
                    hierarchical_mean(
                        [
                            r
                            for r in rows
                            if r["model"] == model
                            and r["partition"] == partition
                            and float(r["budget_ratio"]) == budget
                        ],
                        "delta",
                    ).values()
                )
                for partition in config["owner_partitions"]
            ]
            result[f"{model}-{budget}"] = gaps[1] - gaps[0]
    return result


if __name__ == "__main__":
    print(json.dumps(run(Path(sys.argv[1])), indent=2))
