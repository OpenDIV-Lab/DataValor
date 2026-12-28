"""Reconstruct public-feature games from original inputs and safe numerical steps."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import yaml
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.preprocessing import StandardScaler

from .feature_contract_market import load_family, model_tables
from .task_games import owner_partition


def reconstruct_feature_games(study: Path, source_root: Path, *, refit=False):
    protocol = yaml.safe_load((study / "frozen_protocol.yaml").read_text())
    games = [json.loads(p.read_text()) for p in sorted((study / "games").glob("*.json"))]
    errors = []
    records = []
    cache = {}
    fits = 0
    for game in games:
        family = game["dataset_family"]
        if family not in cache:
            ds, task, digest = load_family(family, protocol, source_root)
            scaler = StandardScaler().fit(ds.x_train)
            train = scaler.transform(ds.x_train)
            design = scaler.transform(ds.x_validation[: protocol["design_point_cap"]])
            pca = PCA(
                n_components=min(protocol["pca_dimensions"], train.shape[1], len(train) - 1),
                svd_solver="full",
            ).fit(train)
            train = pca.transform(train)
            design = pca.transform(design)
            # Independent broadcasting distance expression, instead of production pairwise_distances.
            distance = np.sqrt(np.sum((train[:, None, :] - design[None, :, :]) ** 2, axis=2))
            cache[family] = (ds, task, digest, train, distance, {})
        ds, task, digest, train, distance, partitions = cache[family]
        partition = game["partition"]
        if partition not in partitions:
            if partition == "iid":
                groups = owner_partition(ds.y_train, protocol["owner_count"], "iid", ds.split_seed)
            else:
                labels = KMeans(
                    n_clusters=protocol["owner_count"], random_state=ds.split_seed, n_init=10
                ).fit_predict(train)
                groups = {
                    f"o{i}": tuple(map(int, np.flatnonzero(labels == i)))
                    for i in range(protocol["owner_count"])
                }
            table, stats = model_tables(ds, task, groups) if refit else (None, {"model_fits": 0})
            fits += stats["model_fits"]
            partitions[partition] = (groups, table)
        groups, heldout = partitions[partition]
        if digest != game["source_hash"]:
            errors.append((game["game_id"], "original_source_hash"))
        if {o: list(rows) for o, rows in groups.items()} != game["owner_rows"]:
            errors.append((game["game_id"], "partition"))
        width = game["bandwidth_scale"] * max(float(np.median(distance)), 1e-12)
        similarity = np.exp(-0.5 * (distance / width) ** 2)
        coverage = np.stack(
            [
                similarity[list(groups[o])].max(axis=0)
                if groups[o]
                else np.zeros(distance.shape[1])
                for o in game["owner_ids"]
            ]
        )
        values = []
        for mask in range(1 << len(groups)):
            chosen = [i for i in range(len(groups)) if mask >> i & 1]
            values.append(float(coverage[chosen].max(axis=0).mean()) if chosen else 0.0)
        delta = float(np.max(np.abs(np.asarray(values) - game["feature_utility"])))
        model_delta = (
            float(np.max(np.abs(np.asarray(heldout) - game["heldout_utility"]))) if refit else None
        )
        if delta > 1e-10:
            errors.append((game["game_id"], "feature_values", delta))
        if refit and model_delta > 1e-12:
            errors.append((game["game_id"], "model_values", model_delta))
        records.append(
            dict(
                game_id=game["game_id"],
                source_hash_verified=digest == game["source_hash"],
                maximum_feature_difference=delta,
                maximum_model_difference=model_delta,
            )
        )
    return dict(
        valid=not errors,
        errors=errors,
        game_count=len(games),
        source_family_count=len(cache),
        model_fits=fits,
        refit=refit,
        games=records,
        scope="Original local public inputs, source checksums, train-only preprocessing, feature-only owner partitions, independently enumerated feature tables, and optional downstream refit. Same-operator reconstruction; no external adoption validation.",
    )
