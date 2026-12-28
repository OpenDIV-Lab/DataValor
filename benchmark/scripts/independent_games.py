"""Build exact 3NN classification utility games from UCI archive receipts."""

import hashlib
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics.pairwise import euclidean_distances
from sklearn.preprocessing import StandardScaler


def load(path, r):
    if hashlib.sha256(path.read_bytes()).hexdigest() != r["sha256"]:
        raise ValueError("archive mismatch")
    data = zipfile.ZipFile(path).read(r["file"])
    if r["file"].endswith(".Z"):
        data = subprocess.run(
            ["gzip", "-dc"], input=data, stdout=subprocess.PIPE, check=True
        ).stdout
    d = (
        pd.read_csv(
            io.BytesIO(data), header=None, sep=r["sep"], na_values=["?"], skiprows=r["skip"]
        )
        .dropna()
        .reset_index(drop=True)
    )
    if r["id"]:
        d = d.iloc[:, 1:]
    y = d.pop(d.columns[r["label"]])
    if len(y) < 120:
        raise ValueError("insufficient rows")
    return d, pd.factorize(y, sort=True)[0]


def games(x, y, seed):
    idx = np.random.default_rng(seed).permutation(len(y))[:480]
    n = len(idx)
    a, b = 3 * n // 5, 4 * n // 5
    train = x.iloc[idx[:a]]
    other = x.iloc[idx[a:]]
    f = pd.get_dummies(train, dtype=float)
    q = pd.get_dummies(other, dtype=float).reindex(columns=f.columns, fill_value=0.0)
    scaler = StandardScaler().fit(f.to_numpy())
    dist = euclidean_distances(scaler.transform(q.to_numpy()), scaler.transform(f.to_numpy()))
    order = np.argsort(dist, axis=1, kind="stable")
    owner = np.arange(a) % 6
    labels = y[idx]
    u, v = [], []
    for mask in range(64):
        use = (mask >> owner) & 1
        if mask:
            near = order[use[order].astype(bool)].reshape(len(q), -1)[:, :3]
            pred = np.array([np.bincount(row).argmax() for row in labels[near]])
        else:
            pred = np.full(len(q), np.bincount(labels[:a]).argmax())
        hit = pred == labels[a:]
        u.append(float(hit[: b - a].mean()))
        v.append(float(hit[b - a :].mean()))
    return dict(
        validation=u,
        test=v,
        n=n,
        split_sha256=hashlib.sha256(idx.astype("<i8").tobytes()).hexdigest(),
    )


def main(root, raw):
    p = root / "audit_v1"
    receipt = json.loads((p / "uci_receipt.json").read_text())
    plan = (p / "independent_plan.json").read_bytes()
    if hashlib.sha256(plan).hexdigest() != receipt["plan"]:
        raise ValueError("plan")
    out = {}
    for k, r in receipt["included"].items():
        x, y = load(raw / (k + ".zip"), r)
        for seed in json.loads(plan)["seeds"]:
            out[k + "-" + str(seed)] = games(x, y, seed)
    payload = json.dumps(out, indent=2) + "\n"
    dest = p / "uci_games.json"
    if "--verify" in sys.argv:
        if dest.read_text() != payload:
            raise ValueError("drift")
    else:
        dest.write_text(payload)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
