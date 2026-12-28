"""End-to-end regressions for the linked experiments, including hostile input fixtures."""

import json
import sys
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parents[1]
DATA = BASE / "outputs/linked_v1"
if not DATA.exists():
    DATA = BASE.parents[1] / "studies/linked_v1"
sys.path.insert(0, str(BASE / "scripts"))
import linked_market as market  # noqa: E402
from match_volume import GRID, mixture  # noqa: E402
from replay_linked import verify_order  # noqa: E402

sys.path.pop(0)

CFG = json.loads((BASE / "configs/linked_v1.json").read_text())


def test_hidden_test_never_enters_valuation_or_purchases():
    bank = dict(
        validation=[i.bit_count() / 6 for i in range(64)], sizes=[1, 2, 3, 4, 5, 6], key="fixture"
    )
    registry = market.build_registry()
    result = market.value(bank, registry)
    for name in ("shapley_exact", "banzhaf_exact", "leave_one_out"):
        assert result["scores"][name] == pytest.approx([1 / 6] * 6)
    assert result["choices"]["rows"] == 56
    assert all(sum(paid.values()) == 3 for paid in result["payments"].values())
    with pytest.raises(ValueError, match="test input"):
        market.value(dict(bank, test=[]), registry)


def test_revalue_without_reclearing():
    case = market.prices(CFG, 0.5, 1, 1)
    zero = market.prices(CFG, -1, 1, 1)
    row = {"pairs": [["b5", "s0"]], "payments": [["b5", "s0", "1"]]}
    before = market.account(row, case, case)
    after = market.account(row, case, zero)
    assert before[2] > 0 and after[2] == -0.5
    assert before[5] == after[5] == 0 and after[6] == 1
    with pytest.raises(ValueError, match="missing"):
        market.account(dict(row, payments=[]), case, zero)
    with pytest.raises(ValueError, match="duplicate"):
        market.account(dict(row, pairs=row["pairs"] * 2), case, zero)


@pytest.mark.parametrize("bad", ["NaN", "-1", "Infinity"])
def test_invalid_payment(bad):
    case = market.prices(CFG, 0.5, 1, 1)
    with pytest.raises(ValueError, match="invalid"):
        market.account({"pairs": [["b5", "s0"]], "payments": [["b5", "s0", bad]]}, case, case)


def test_weighted_volume_and_no_extrapolation():
    v = {x: x * x for x in GRID}
    w = mixture(v, 0.47)
    assert sum(w.values()) == pytest.approx(1)
    assert sum(v[k] * p for k, p in w.items()) == pytest.approx(0.47)
    with pytest.raises(ValueError):
        mixture(v, 2)


def test_archived_negative_control_and_held_source():
    pricing = json.loads((DATA / "pricing.json").read_text())
    for trader in CFG["traders"]:
        cell = pricing["rows-" + trader]
        assert cell["same"] == pytest.approx(cell["separate"])
    grid = market.pd.read_csv(DATA / "volume.csv")
    held = json.loads((DATA / "volume.json").read_text())["held_source"]["sources"]
    for source, record in held.items():
        volume = grid[grid.source != source].groupby("factor").matches.mean().to_dict()
        assert sum(volume[float(k)] * v for k, v in record["weights"].items()) == pytest.approx(
            volume[-1]
        )


def test_sale_replay_no_changes_in_ids(tmp_path):
    (tmp_path / "validation.json").write_bytes((DATA / "validation.json").read_bytes())
    (tmp_path / "seal.json").write_bytes((DATA / "seal.json").read_bytes())
    (tmp_path / "orders.jsonl.gz").write_bytes(b"replaced")
    with pytest.raises(ValueError, match="changed"):
        market.main(BASE / "configs/linked_v1.json", tmp_path, "evaluate")


def test_six_adapters_match_restricted_reference():
    results = json.loads((DATA / "six.json").read_text())
    old = json.loads((DATA.parent / "transfer_checks_v1/scale_result.json").read_text())
    assert len(results) == 48
    for key, r in old.items():
        v = results[key + "-uniform-generalized_proportional_share"]
        for metric in ["gap", "switch", "interval"]:
            assert v[metric] == pytest.approx(r[metric])
    for row in results.values():
        assert abs(row["gap"]) <= row["switch"] + 1e-12
        if row["switch"]:
            assert row["conditional"] * row["switch"] / 100 == pytest.approx(row["gap"])
        else:
            assert row["conditional"] is None


def test_six_order_detects_delivery_tampering():
    with (DATA / "six.jsonl").open() as stream:
        r = json.loads(next(stream))
    verify_order(r, {})
    r["counts"][0][2] += 1
    with pytest.raises(ValueError, match="delivery counts"):
        verify_order(r, {})


def test_predeclared_sign_p_values():
    assert market.paired(market.pd.Series([1.0] * 12))["p"] == pytest.approx(2 / 4096)
    assert market.paired(market.pd.Series([0.0] * 12))["p"] == 1
    assert market.paired(market.pd.Series([1.0] * 9 + [-1.0] * 3))["p"] == pytest.approx(
        0.14599609375
    )


def test_recalibration_excludes_every_copy_of_held_source():
    import pandas as pd
    from volume_uncertainty import analyze

    df = pd.read_csv(DATA / "volume.csv", float_precision="round_trip")
    result = analyze(CFG, df)
    control = json.loads((DATA / "volume.json").read_text())
    for metric in ["matches", "surplus", "shortfall"]:
        assert result[metric]["point"] == pytest.approx(
            control["held_source"][metric] - control["separate"][metric]
        )
    assert result["loss_pp"]["point"] == pytest.approx(
        100 * (control["held_source"]["share"] - control["separate"]["share"])
    )
    with pytest.raises(ValueError, match="unbalanced"):
        analyze(CFG, df.iloc[1:])
