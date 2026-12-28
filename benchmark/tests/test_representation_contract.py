"""Nominal category names must not impose a distance in one-hot geometry."""

import numpy as np
from datamechbench.heldout_sources import build_owner_dataset_from_arff
from sklearn.metrics import pairwise_distances
from sklearn.preprocessing import StandardScaler


def source(path, names):
    rows = [f"{names[i % 3]},{i % 7},{i % 2}" for i in range(120)]
    path.write_text(
        "@RELATION nominal\n@ATTRIBUTE category {"
        + ",".join(names)
        + "}\n@ATTRIBUTE numeric NUMERIC\n@ATTRIBUTE target {0,1}\n@DATA\n"
        + "\n".join(rows)
        + "\n"
    )


def test_onehot_geometry_is_invariant_to_nominal_relabeling(tmp_path):
    first = tmp_path / "first.arff"
    second = tmp_path / "second.arff"
    source(first, ["a", "b", "c"])
    source(second, ["y", "a", "z"])
    matrices = {}
    for encoding in ["ordinal", "onehot"]:
        values = []
        for path in [first, second]:
            ds = build_owner_dataset_from_arff(
                path,
                dataset_id="nominal",
                target_attribute="target",
                seed=941,
                maximum_rows=120,
                categorical_encoding=encoding,
            )
            scale = StandardScaler().fit(ds.x_train)
            values.append(
                pairwise_distances(
                    scale.transform(ds.x_train), scale.transform(ds.x_validation), squared=True
                )
            )
        matrices[encoding] = values
    assert np.allclose(*matrices["onehot"], atol=1e-12)
    assert not np.allclose(*matrices["ordinal"], atol=1e-6)
