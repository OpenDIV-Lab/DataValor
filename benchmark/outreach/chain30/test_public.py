"""Metamorphic checks on the disjoint public reference."""

import numpy as np
import pandas as pd
from public import fit


def test_separate_reference_and_test():
    seed = 63101
    rng = np.random.default_rng(8313)
    x = pd.DataFrame(rng.normal(size=(240, 4)))
    y = np.arange(240) % 2
    order = np.random.default_rng(seed).permutation(len(y))
    train, val, test = np.split(order, [144, 192])
    ref, inventory = np.split(train, [len(train) // 5])
    y[ref] = 0
    y[val[:30]] = 0
    y[val[30:]] = 1
    baseline = fit(x, y, seed)
    assert baseline["base"][0][0][0] == 30
    transformed = y.copy()
    transformed[test] = 1 - y[test]
    heldout = fit(x, transformed, seed)
    for field in ("base", "extra"):
        a, b = np.array(baseline[field]), np.array(heldout[field])
        assert np.array_equal(a[..., 0], b[..., 0])
        assert np.all(a[..., 1] + b[..., 1] == 48)
    changed = y.copy()
    changed[inventory] = 1
    x.iloc[inventory] *= 10
    revised = fit(x, changed, seed)
    assert revised["base"][0] == baseline["base"][0]
    for hits in revised["base"][1:]:
        assert hits[0][0] == hits[1][0] == len(val) - 30
