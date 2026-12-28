import importlib
import json
import sys
from decimal import Decimal
from itertools import product
from pathlib import Path

import numpy as np
import pytest

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE / "outputs"
if not (ROOT / "audit_v1").is_dir():
    ROOT = BASE.parents[1] / "studies"
sys.path.insert(0, str(BASE / "scripts"))
prices = importlib.import_module("rank_coupling")
credit = importlib.import_module("receipt_sensitivity")
licenses = importlib.import_module("license_fallback")
sys.path.pop(0)


def read(name):
    return json.loads((ROOT / "audit_v1" / (name + ".json")).read_text())


def test_exact_interactions():
    # Direct seven-ID game, independently enumerate every marginal including the duplicate.
    for seed, i in product(range(3), range(6)):
        h = np.random.default_rng(seed).integers(0, 30, 64).tolist()
        b, d = credit.marginals(h)
        u = [h[(m & 63) | ((1 << i) if m & 64 else 0)] for m in range(128)]
        scores = [
            sum(u[m | j] - u[m] for m in range(128) if not m & j) for j in [1, 2, 4, 8, 16, 32, 64]
        ]
        assert scores[-1] == scores[i] == b[i]
        for j in set(range(6)) - {i}:
            assert scores[j] == 2 * b[j] + d[i][j]


def test_ties_and_bad_hits():
    assert credit.payouts([1] * 7, [0, 1, 2, 3, 4, 5, 0], 0, [0] * 64)[0] == credit.F(6, 7)
    with pytest.raises(ValueError):
        credit.hits([0.55] * 64, 3)
    with pytest.raises(ValueError):
        credit.marginals([1] * 63)


def test_replay_receipts():
    for name, data in credit.audit(ROOT / "audit_v1").items():
        assert (ROOT / "audit_v1" / name).read_text() == data
    d = read("receipts")
    assert d["threshold_curve"][:3] == [15, 15, 8]
    assert d["delta"]["net"] < 0 < d["delta"]["positive_part"]
    assert d["delta"]["cost_counts"][-1] == 0


def test_assignments_against_exhaustive_decimal():
    p = ROOT / "independent_holdout_v1"
    profiles = json.loads((p / "price_profiles.json").read_text())
    ids = [0, 1, 5308, 20127, 33113, 40319]
    for path in sorted((p / "selection/games").glob("*feature_cluster*.json"))[::19]:
        g = json.loads(path.read_text())
        quality = np.asarray(g["validation_utility"])[prices.BITS]
        sizes = [len(g["owner_rows"][o]) for o in g["owner_ids"]]
        for profile in profiles:
            ranks = prices.RANKS[ids]
            cover, density = prices.choices(g, prices.domain(profile), ranks)
            sorted_prices = sorted(map(Decimal, profile["reported_costs"].values()))
            for j, rank in enumerate(ranks):
                costs = [None] * 8
                for i, o in enumerate(sorted(range(8), key=quality.__getitem__)):
                    costs[o] = sorted_prices[rank[i]]
                left = sum(costs) * Decimal(".15")
                feasible = prices.affordable_masks(costs, left)
                for k, t in enumerate(g["feature_tables"].values()):
                    best = max(t[m] for m in feasible)
                    assert min(m for m in feasible if t[m] >= best - 1e-12) == cover[k, j]
                mask = 0
                for i in sorted(range(8), key=lambda i: -Decimal(sizes[i]) / costs[i]):
                    if costs[i] <= left:
                        mask |= 1 << i
                        left -= costs[i]
                assert mask == density[j]


def test_tied_rank_invariance():
    v = np.arange(40320)
    assert np.allclose(prices.average_ties(np.ones(8), v), v.mean())
    assert np.array_equal(prices.average_ties(np.arange(8), v), v)
    d = read("coupling")
    assert d["common"]["uniform"] == d["random_tie"]["uniform"]
    assert d["zero_rank"][0] < 0 < d["zero_rank"][1]
    assert all(x["low"] < 0 < x["high"] for x in d["omissions"].values())


def test_market_accounting():
    for r in read("fallback").values():
        assert r["empty"] + r["retained"] + r["matched"] == 432
        blocks = list(r["blocks"].values())
        assert len(blocks) == 12
        assert all(r[k] == v for k, v in licenses.intervals(blocks).items())
        blocks[0][1] += 1
        with pytest.raises(ValueError):
            licenses.intervals(blocks)


def test_transfer_signs_and_holm():
    from scipy.stats import binomtest

    d = read("transport")
    assert d["positive_surplus_markets"] == 131
    tests = d["contrasts"]
    assert len(tests) == 6
    adj = 0.0
    for i, (name, r) in enumerate(sorted(tests.items(), key=lambda x: x[1]["p"])):
        vals = list(r["blocks"].values())
        assert len(vals) == {"V": 18, "P": 13, "T": 12}[name[0]]
        p = binomtest(sum(x > 0 for x in vals), sum(x != 0 for x in vals)).pvalue
        adj = min(1, max(adj, p * (6 - i)))
        assert r["holm"] == pytest.approx(adj)
        assert r["effect"] == pytest.approx(np.mean(vals))


def test_seller_level_receipts_against_full_enumeration():
    from datamechbench.runner import build_registry

    sys.path.insert(0, str(BASE / "scripts"))
    try:
        from identity_slots import choices
    finally:
        sys.path.pop(0)
    registry = build_registry()
    games = read("uci_games")
    for g in games.values():
        for r in credit.evaluate(g):

            def pay(n, cap):
                draws = choices(g["validation"], r["owner"], n, "banzhaf_exact", registry, cap)[1][
                    3
                ]
                return credit.F(sum(v for m, v in draws), len(draws))

            base = pay(1, False)
            assert pay(2, False) - base == r["delta"]
            assert pay(2, True) - base == r["late"]
