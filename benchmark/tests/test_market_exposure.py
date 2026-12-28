import importlib
import json
import sys
from fractions import Fraction as F
from pathlib import Path

import numpy as np
import pytest

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE / "outputs"
if not (ROOT / "audit_v1").is_dir():
    ROOT = BASE.parents[1] / "studies"
sys.path.insert(0, str(BASE / "scripts"))
copy = importlib.import_module("copy_certificate")
paired = importlib.import_module("paired_offers")
disclosure = importlib.import_module("disclosure_trial")
refresh = importlib.import_module("refresh")
info = importlib.import_module("price_information")
supply = importlib.import_module("supply_pairs")
merge = importlib.import_module("merge_risk")
award = importlib.import_module("award_order")
bridge = importlib.import_module("procurement_bridge")
sys.path.pop(0)


def test_expanded_game():
    for seed in range(4):
        v = np.random.default_rng(seed).integers(0, 12, 64).tolist()
        b, d = copy.marginals(v)
        for i in range(6):
            for m in range(1, 6):
                u = [v[(j & 63) | ((1 << i) if j >> 6 else 0)] for j in range(1 << (5 + m))]
                scores = [
                    sum(u[t | bit] - u[t] for t in range(len(u)) if not t & bit)
                    for bit in (1 << j for j in range(m + 5))
                ]
                for k in [1, 3, 6]:
                    cut = sorted(scores, reverse=True)[k - 1]
                    q = F(k - sum(x > cut for x in scores), scores.count(cut))
                    expected = m * (1 if scores[i] > cut else q if scores[i] == cut else 0)
                    assert copy.payout(b, d, i, m, k) == expected


def test_all_tied_limit():
    b, d = copy.marginals([0] * 64)
    sup, m, stop = copy.certificate(b, d, 0, 3)
    assert m is None and sup == F(5, 2)
    for cost in [F(1, 2), F(1, 1000)]:
        v, idx, _ = copy.certificate(b, d, 0, 3, cost)
        assert v == max(
            copy.payout(b, d, 0, j, 3) - cost * (j - 1) - F(1, 2) for j in range(1, 500)
        )
        assert idx >= 1
    with pytest.raises(ValueError):
        copy.certificate(b, d, 0, 3, F(-1))


def test_bound_per_owner():
    cases = json.loads((ROOT / "audit_v1/uci_games.json").read_text())
    summary = copy.run(ROOT / "audit_v1")
    assert len(summary["rows"]) == 324
    for r in summary["rows"]:
        g = cases[r["game"]]
        n = g["n"]
        b, d = copy.marginals(copy.hits(g["validation"], 4 * n // 5 - 3 * n // 5))
        i = r["owner"]
        base = copy.payout(b, d, i, 1, 3)
        changes = [copy.payout(b, d, i, m, 3) - base for m in range(1, 81)]
        assert changes[r["at"] - 1] == max(changes) == F(r["gain"])
        for fee, answer in zip([F(1, 4), F(1, 2), 1], r["paid"], strict=True):
            assert max(x - j * fee for j, x in enumerate(changes)) == F(answer)


def test_prices_and_purchases():
    profiles = json.loads((ROOT / "audit_v1/paired_prices.json").read_text())
    for item in profiles.values():
        x = np.array(item["draws"])
        assert x.shape == (156, 8) and np.allclose(x.sum(axis=1), 1)
    folder = ROOT / "independent_holdout_v1/selection/games"
    game = json.loads(next(folder.glob("*feature_cluster*forest.json")).read_text())
    with pytest.raises(ValueError):
        paired.decide(game, np.zeros((2, 8)))
    costs = np.array(item["draws"])
    masks = paired.decide(game, costs)
    for j, prices in enumerate(costs):
        domain = [
            m for m in range(256) if sum(prices[i] for i in range(8) if m >> i & 1) <= 0.15 + 1e-12
        ]
        for row, table in enumerate(game["feature_tables"].values()):
            assert masks[row, j] in domain
            assert table[masks[row, j]] >= max(table[m] for m in domain) - 1e-12


def test_positive_cut_and_unique_delivery():
    assert disclosure.settle([0, -1], [0, 1], 0, [7, 1, 2, 3]) == (0, 7)
    assert disclosure.settle([3, 3, 1, 1], [0, 0, 1, 2], 0, list(range(8))) == (2, 4)


def test_known_additive_scores():
    v = [sum(x for i, x in enumerate([10, 4, 3, 2, 1, 1]) if m >> i & 1) for m in range(64)]
    r = disclosure.trial(dict(validation=v, test=v))
    assert r["wins"] == r["attempts"] == r["timed"] == 1
    assert r["buyer_loss"] == F(3, 10**6)
    assert r["winner"] == 2 * r["random"]


def test_disclosure_sources():
    def read(which):
        return json.loads((ROOT / "audit_v1" / f"disclosure_{which}.json").read_text())

    plan, games = read("plan"), read("games")
    assert len(games) == 12
    assert disclosure.summarize(plan, games) == read("results")
    games["1"].pop()
    with pytest.raises(ValueError, match="split mismatch"):
        disclosure.summarize(plan, games)


def test_disclosure_commitment():
    import hashlib

    p = ROOT / "audit_v1" / "disclosure_plan.json"
    assert (
        hashlib.sha256(p.read_bytes()).hexdigest()
        == "bbdf90e0b3ec17af74c7489c8d2a2fe86d35b53d9db8675b73f27f420770a429"
    )
    g = dict(validation=[0] * 64, test=[0] * 64)
    assert all(v == 0 for v in disclosure.trial(g).values())


def test_rival_exit_expanded():
    v = np.random.default_rng(285).integers(0, 100, 64).tolist()
    for j in range(6):
        b, d = copy.marginals([v[m & ~(1 << j)] for m in range(64)])
        owners = [k for k in range(6) if k != j]

        def brute(ids, i):
            u = [
                v[sum(1 << k for k in {o for h, o in enumerate(ids) if m >> h & 1})]
                for m in range(1 << len(ids))
            ]
            scores = [
                sum(u[m | a] - u[m] for m in range(len(u)) if not m & a)
                for a in [1 << k for k in range(len(ids))]
            ]
            return disclosure.settle(scores, ids, i, [0] * 64)[0]

        for i in owners:
            assert brute(owners + [i], i) - brute(owners, i) == refresh.restricted(b, d, i, owners)


def test_trade_mask_leakage():
    with pytest.raises(ValueError, match="leakage"):
        refresh.clear_pair(dict(test=[0] * 64), {}, None, 1, False)


def test_refresh_plan():
    import hashlib

    p = ROOT / "audit_v1" / "refresh_plan.json"
    assert (
        hashlib.sha256(p.read_bytes()).hexdigest()
        == "f0589793192e8d8ca3a94b787edf2e1441513a011026042ba832735e15fdf917"
    )
    r = json.loads((p.parent / "refresh_results.json").read_text())
    for row in (r["primary"], r["control"]):
        assert row["loss_same"] - row["loss_fresh"] == row["shared"] + row["turnover"]
        assert row["markets"] == 720


def test_price_bounds_witness():
    q, g = info.load(ROOT / "audit_v1/coupling.csv")
    d = info.interval(q, g, "01??????")
    assert d["count"] == 720
    for key in ("low", "high"):
        assert info.interval(q, g, d[key + "_witness"])[key] == d[key]
    with pytest.raises(ValueError):
        info.interval(q, g, "11??????")


def test_partial_rank_frontier():
    from itertools import permutations

    q = np.array(list(permutations(range(4))))
    g = np.where(q[:, 2] < 2, -1, 1)
    assert info.frontier(q, g)["1"]["best"]["prices"] == [2]
    assert info.frontier(q, g, g + 1)["1"]["best"]["resolved"] == 2


def test_price_omission():
    d = json.loads((ROOT / "audit_v1/price_information.json").read_text())
    for row in d["examples"].values():
        assert row["sensitivity_min"] <= row["low"] <= row["high"] <= row["sensitivity_max"]
    for k, v in d["sensitivity"].items():
        assert v["best"]["resolved"] <= d["frontier"][k]["best"]["resolved"]


def test_provider_tie():
    rows = [dict(provider=k, price="2") for k in ("A", "A", "B")]
    assert supply.cost(rows)["ambiguous"]
    assert not supply.cost(rows)["forced_same"]
    assert supply.cost(rows[:2])["diverse"] is None


def test_volume_rule():
    rows = [
        dict(provider=k, price="2", volume=x) for k, x in zip("ABC", ["0", "2", "4"], strict=True)
    ]
    assert supply.cost(rows, True)["minimum"] == "4"
    rows[-1]["volume"] = "4.01"
    assert supply.cost(rows, True) is None


def test_suppliers():
    src = ROOT / "audit_v1"
    rows = json.loads((src / "supply_rows.json").read_text())
    data = json.loads((src / "supply_results.json").read_text())
    for key in ("all", "single", "volume"):
        out = supply.analyze(rows, key)
        assert out == data[key]
        assert out["forced"] == out["no_alternative"] + out["premium"]


def test_cap_all_tied():
    g = dict(n=50, validation=[0.5] * 64, test=[0.6] * 64)
    for r in merge.difference(g):
        assert r["reduction"] == 100
        assert r["false_loss"] == F(1, 2)
        assert r["avoided"] == F(6, 7) - F(1, 2)
        assert r["early_true"] == r["early_false"] == 0


def test_cap_no_income_increase():
    for seed in range(10):
        g = dict(
            n=50,
            validation=(np.random.default_rng(seed).integers(0, 11, 64) / 10).tolist(),
            test=[0] * 64,
        )
        rows = merge.difference(g)
        assert sum(r["false_loss"] for r in rows) == 3
        assert all(r["reduction"] >= 0 for r in rows)


def test_precision_break_even():
    m = json.loads((ROOT / "audit_v1/merge_risk.json").read_text())
    s = m["summary"]
    x = s["precision"]["point"]
    assert x * s["avoided"]["effect"] == pytest.approx((1 - x) * 0.5)
    assert m["primary_bonferroni"] == pytest.approx(0.01507568359375)


def test_awards_no_support():
    assert award.compare([(0, i) for i in range(10)]) is None
    assert award.compare([(i, i) for i in range(9)]) is None


def test_award_expectation():
    from itertools import permutations

    rows = [(j // 2, j % 3) for j in range(10)]
    c = award.compare(rows)
    assert c["pairs"] == 4 and c["matches"] == 0
    assert c["numerator"] == sum(a == b for (_, a), (_, b) in permutations(rows, 2))


def test_award_planned_hash():
    import hashlib

    assert (
        hashlib.sha256((ROOT / "audit_v1/award_plan.json").read_bytes()).hexdigest()
        == "70d5653ffdfefeec453cc424f039f4f466dda18f0b9fcacb8a42642db756991f"
    )


def test_bridge_mask():
    assert bridge.ValidationGame(list(range(256))).utility_for_owners(["o2", "o0", "o2"]) == 5
    with pytest.raises(ValueError):
        bridge.ValidationGame([])


def test_bridge_plan():
    import hashlib

    p = ROOT / "audit_v1/bridge_plan.json"
    assert (
        hashlib.sha256(p.read_bytes()).hexdigest()
        == "647d3c9ccbbbc4a3d4e8ef852f2773bcfa1731b4094c85aad67c5dea00a37399"
    )
    cfg = json.loads(p.read_text())
    assert not set(cfg["dates"]) & set(cfg["pilot_exclusions"])


def test_bridge_sign():
    assert bridge.sign([0] * 10)["p"] == 1
    assert bridge.sign([-1] * 10)["p"] == 2 / 1024
