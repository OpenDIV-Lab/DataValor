import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy.optimize import linprog

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE / "outputs"
if not (ROOT / "audit_v1").is_dir():
    ROOT = BASE.parents[1] / "studies"
sys.path.insert(0, str(BASE / "scripts"))
from agency_replay import METHODS, summary  # noqa: E402
from buyer_audit import GRID, decompose, vertices  # noqa: E402
from check_query_proof import check  # noqa: E402
from compare_buyers import compare  # noqa: E402
from replicate_units import report  # noqa: E402
from score_schedule import estimate  # noqa: E402
from seller_audit import study  # noqa: E402
from shared_queries import certify, solve  # noqa: E402

sys.path.pop(0)


def load(name):
    return json.loads((ROOT / "audit_v1" / (name + ".json")).read_text())


def test_shared_buyer_and_turnover_have_opposite_signs():
    assert list(decompose({"a": 0, "b": 1}, {"a": 1, "c": 0})) == [2, 2, 1, 1, 1, 0, 1, 0, 1]


def test_sharp_bounds_against_linear_program():
    r = load("buyers")
    both = []
    for item in r["by_source"].values():
        grid = np.array([item["counts"][str(f)] for f in GRID])
        vals = []
        for sign in (1, -1):
            fit = linprog(
                sign * grid[:, 3], A_eq=[np.ones(len(grid)), grid[:, 1]], b_eq=[1, item["target"]]
            )
            assert fit.success
            vals.append(fit.fun * sign)
        assert vals == pytest.approx(item["bounds"])
        assert item["price"] + item["turnover"] == pytest.approx(item["gap"])
        both.append(vals)
    assert 100 * np.sum(both, axis=0) / r["local"]["target"] - r["local"][
        "loss_old"
    ] == pytest.approx(r["bounds"])


def test_unreachable_and_flat():
    assert not list(vertices(dict.fromkeys(GRID, 1), 2))
    assert len(list(vertices(dict.fromkeys(GRID, 1), 1))) == len(GRID)


def test_joint_grid_matches_base():
    v = json.loads((ROOT / "linked_v1/volume.json").read_text())
    x = load("stress")
    assert len(x) == 27
    for key, name in [("same", "reuse"), ("separate", "separate")]:
        assert x["1-6-1"][name] == pytest.approx(
            dict(matches=v[key]["matches"], loss=100 * v[key]["share"], surplus=v[key]["surplus"])
        )


def test_agency_panel():
    d = pd.read_csv(ROOT / "audit_v1/efficiency.csv", float_precision="round_trip")
    assert len(d) == 5940 and not d.duplicated(["period", "bank", "budget", "unit"]).any()
    assert d[METHODS].ge(0).all().all() and d[METHODS].le(1.00000001).all().all()
    assert summary(d) == load("resolution")
    for block in [("feb", "oct"), ("listing", "compressed")]:
        assert d[d.period.isin(block)].groupby(["unit", "bank", "budget"]).size().eq(2).all()


def test_seller_recompute():
    d = study(ROOT)
    assert d == load("sellers")
    for k, v in d.items():
        assert v["selection"] == d[k.replace("original", "proportional")]["selection"]
        assert 0 <= v["refusal"] <= 25


def test_auction_decomposition_generalizes():
    results = load("auctions")
    assert not results["common_exclusions"]
    assert len(results["rows"]) == 60
    local = load("buyers")["local"]
    for name in ["mcafee", "trade_reduction", "sbba", "lottery_muda", "vickrey_muda"]:
        cell = results[name]["common"]
        assert cell["sources"] == 12
        assert cell["shared"] + cell["turnover"] == pytest.approx(cell["change"])
        assert 0 <= cell["overlap"] <= 100
        if name == "mcafee":
            assert cell["change"] == pytest.approx(local["gap"])
            assert cell["shared"] == pytest.approx(local["price"])
    for row in results["rows"]:
        assert row["counts"][0] == pytest.approx(row["counts"][1])


def test_exact_market_match_and_customer_ids():
    p = load("preferences_results")
    common = set.intersection(*[{r["market"] for r in g["rows"]} for g in p.values()])
    assert len(common) == 125
    for name, entry in p.items():
        assert entry["positive"] >= len(entry["rows"])
        for r in entry["rows"]:
            assert len(r["old"]) == len(r["new"]) > 0
            if name == "uniform":
                assert set(r["old"]) == set(r["new"])
        rows = [r for r in entry["rows"] if r["market"] in common]
        assert sum(set(r["old"]) != set(r["new"]) for r in rows) == entry["common"]["switched"]
        assert sum(len(set(r["new"]) - set(r["old"])) for r in rows) == entry["common"]["replaced"]


def test_two_ledger_api():
    import csv

    with (BASE / "configs/buyer_example.csv").open() as f:
        rows = list(csv.DictReader(f))
    data = compare(rows)
    assert data["payment_pp"] == 0 and data["turnover_pp"] == -50
    more = compare(rows + [dict(rows[2], buyer="D", payment="9")])
    assert more["gap_pp"] == pytest.approx(
        sum(more[k] for k in ("payment_pp", "turnover_pp", "denominator_pp"))
    )
    with pytest.raises(ValueError, match="changed"):
        compare(rows[:2] + [dict(rows[2], test_value="4")])
    with pytest.raises(ValueError, match="duplicate"):
        compare(rows + rows)


def test_support_and_matching():
    pref = load("preferences_results")
    for k, d in load("support").items():
        assert len(d["blocks"]) == 12
        assert sum(x["markets"] for x in d["blocks"].values()) == 125
        assert d["market_gap"] == pytest.approx(pref[k]["common"]["gap"])
        assert d["market_gap"] - d["source_gap"] == pytest.approx(d["contrast"])
        for r in d["blocks"].values():
            before, after = r["counts"]
            assert before[0] == pytest.approx(before[1])
            assert before[0] == pytest.approx(after[0])
            assert before[2] == pytest.approx(after[2])


def test_listing_branch_and_platform_omissions():
    data = load("listings")
    b = load("branch")
    assert b["rows"] == data["rows"] == 2808
    z = b["weighted"]
    assert (z["singleton"] + z["greedy"]) / 2 == pytest.approx(data["means"]["jt_random_eom"])
    for key in data["stable"]:
        a, c = key.split("-")
        for k in data["platforms"]:
            assert (
                abs(np.mean([v[a] - v[c] for j, v in data["platforms"].items() if j != k])) > 0.05
            )


def test_shared_minimum_and_nonadaptive_bound():
    from itertools import product

    a = np.array([[3, 2, 1], [1, 2, 3]])
    for tolerance in (0, 0.5, 1, 2):
        plan = solve(a, 100, tolerance)
        minimum = min(
            sum(x) for x in product([0, 1], repeat=3) if max(a @ (1 - np.array(x))) <= 2 * tolerance
        )
        assert plan["queries"] == minimum
        assert plan["lower"] <= minimum


def test_query_certificate_and_tampering():
    d = load("queries")
    certify(ROOT, d)
    r = d["equal"]["schedules"]["0.1"]
    r["lower"] += 1
    with pytest.raises(ValueError, match="lower"):
        certify(ROOT, d)
    r["lower"] -= 1
    r["indices"][1] = r["indices"][0]
    with pytest.raises(ValueError, match="indices"):
        certify(ROOT, d)


def test_score_calls_and_adversarial_endpoint():
    keys = [["a", 1], ["b", 2]]
    row = {"comparisons": {"x": {"terms": [["a", 1, "1/4"], ["b", 2, "-1/4"]]}}}
    sealed = {"keys": keys, "schedules": {"12.5": {"indices": [0]}}}
    calls = []
    result = estimate(row, sealed, "12.5", lambda k, m: calls.append((k, m)) or 1)
    assert calls == [("a", 1)]
    assert result["x"] == {"center": 12.5, "radius": 12.5}


def test_selection_and_platform_subsets():
    s = load("sensitivity")
    assert s["included"]["n"] + s["excluded"]["n"] == 432
    assert s["included"]["sources"] == s["excluded"]["sources"] == 12
    assert sum(len(s[str(k)]["groups"]) for k in range(1, 6)) == 31


def test_independent_certificate_fails_on_corrupted_leaf(tmp_path):
    import shutil

    assert check(ROOT) == dict(comparisons=18, leaves=32, optimal=488)
    for file in ["audit_v1/queries.json", "transfer_checks_v1/contrast.json"]:
        (tmp_path / file).parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT / file, tmp_path / file)
    proof = load("proof")
    leaf = proof
    while isinstance(leaf, dict):
        leaf = leaf["left"]
    leaf[:] = ["0"] * len(leaf)
    (tmp_path / "audit_v1/proof.json").write_text(json.dumps(proof))
    with pytest.raises(ValueError, match="weak leaf"):
        check(tmp_path)


def test_disjoint_replication():
    p = ROOT / "audit_v1"
    data = pd.read_csv(p / "replication.csv", float_precision="round_trip")
    assert not set(data.unit) & json.loads((p / "agency.json").read_text())["profiles"].keys()
    assert set(data.unit) == set(json.loads((p / "november.json").read_text())["profiles"])
    assert report(data) == json.loads((p / "replication.json").read_text())
    with pytest.raises(ValueError, match="assignment"):
        report(data.iloc[1:])


def test_equal_raw_banzhaf_can_buy_two_slots():
    from datamechbench.runner import build_registry

    sys.path.insert(0, str(BASE / "scripts"))
    try:
        from identity_slots import choices
    finally:
        sys.path.pop(0)
    u = [(4 * (m & 1) + ((m >> 1) & 1)) / 5 for m in range(64)]
    args = ("banzhaf_exact", build_registry())
    raw, base = choices(u, 0, 1, *args)
    new, after = choices(u, 0, 2, *args)
    assert raw == pytest.approx(new)
    assert base[2] == [(3, 1)] and after[2] == [(1, 2)]
    assert choices(u, 0, 2, *args, cap=True)[1][2] == base[2]


def test_identity_counts():
    d = pd.read_csv(ROOT / "audit_v1/identities.csv")
    for _, g in d.groupby(["method", "slots"]):
        assert len(g) == 432 and g.source.nunique() == 12
        assert not g.duplicated(["key", "owner"]).any()
    b = d[(d.method == "banzhaf_exact") & (d.slots == 3)]
    assert b.raw_change.abs().max() < 1e-10
    assert b.profit.sum() == 112 and b.cap_gain.sum() == 8


def test_source_sign_and_holm():
    from scipy.stats import binomtest

    result = json.loads((ROOT / "audit_v1/uci_results.json").read_text())
    sources = list(result["sources"].values())
    assert len(sources) == 18
    effects = [[r["gains"] / 18 - 0.1 for r in sources], [r["gains"] - r["late"] for r in sources]]
    ps = []
    for k, e in zip(["primary", "secondary"], effects, strict=True):
        p = binomtest(sum(v > 0 for v in e), sum(v != 0 for v in e)).pvalue
        assert p == pytest.approx(result["tests"][k]["p"])
        ps.append(p)
    assert result["tests"]["secondary"]["holm"] == pytest.approx(2 * min(ps))
    assert result["tests"]["primary"]["holm"] == pytest.approx(max(max(ps), 2 * min(ps)))


def test_source_partition():
    import hashlib

    path = ROOT / "audit_v1"
    r = json.loads((path / "uci_receipt.json").read_text())
    plan = (path / "independent_plan.json").read_bytes()
    assert hashlib.sha256(plan).hexdigest() == r["plan"]
    assert set(r["included"]).isdisjoint(r["excluded"])
    assert set(r["included"]) | set(r["excluded"]) == set(json.loads(plan)["sources"])
    games = json.loads((path / "uci_games.json").read_text())
    assert len(games) == len({v["split_sha256"] for v in games.values()}) == 54
    assert all(len(v["test"]) == len(v["validation"]) == 64 for v in games.values())
