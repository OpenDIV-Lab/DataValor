"""Check the score-free screen against actual delivered subsets."""

import importlib.util
from itertools import combinations
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "delivery_resolution", Path(__file__).resolve().parents[1] / "scripts/delivery_resolution.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_payment_screen_for_arbitrary_shock_counts():
    for n in range(1, 10):
        sellers = set(range(n))
        for d in range(n + 1):
            a = set(range(0, d, 2))
            b = set(range(1, d, 2))
            for k in range(n + 1):
                support = list(combinations(sellers, k))
                changes = sum(sellers - (set(s) - a) != sellers - (set(s) - b) for s in support)
                assert module.switch_rate(n, d, k) == pytest.approx(changes / len(support))


def test_randomized_expectations(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from core_purchases import design_mean

    for name, prob in [("cgl_randomized", 0.6), ("jt_random_eom", 0.5)]:
        rows = [
            dict(
                case="a",
                seed=s,
                method=name,
                metric=int(s == 71),
                dataset_family="f",
                platform="p",
                price_mode="m",
            )
            for s in [13, 37, 71]
        ]
        assert design_mean(rows, "metric") == {"f": prob}
        with pytest.raises(ValueError, match="missing"):
            design_mean(rows[:2], "metric")
        rows[0]["metric"] = 3
        with pytest.raises(ValueError, match="nonconstant"):
            design_mean(rows, "metric")


def test_schedule_is_minimal_for_arbitrary_scores(monkeypatch):
    from fractions import Fraction

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from contrast_plan import schedule

    terms = [["x", 0, "-1/4"], ["x", 1, "1/2"], ["x", 2, "-1/8"], ["x", 3, "-1/8"]]
    for tol in [Fraction(i, 16) for i in range(8)]:
        ids, radius = schedule(terms, tol)
        assert radius <= 100 * tol
        for smaller in combinations([1, 2, 3], max(0, len(ids) - 1)):
            if ids:
                assert (
                    sum(abs(Fraction(w)) for _, m, w in terms if m and m not in smaller) > 2 * tol
                )


def test_all_sparse_payment_gaps_match_enumeration():
    import json
    from fractions import Fraction

    outputs = Path(__file__).resolve().parents[1] / "outputs" / "transfer_checks_v1"
    if not outputs.exists():
        outputs = Path(__file__).resolve().parents[3] / "studies" / "transfer_checks_v1"
    results = json.loads((outputs / "contrast.json").read_text())
    full = json.loads((outputs / "support.json").read_text())
    assert len(results["equal"]["gaps"]) == 18
    for key, gap in results["equal"]["gaps"].items():
        b, m = key.split("-", 1)
        assert gap == pytest.approx(full[b][m]["allocation"], abs=1e-10)
        assert results["equal"]["comparisons"][key]["switch"] == pytest.approx(
            full[b][m]["different"]
        )
    for result in results.values():
        for key, row in result["comparisons"].items():
            assert abs(result["gaps"][key]) <= row["tv"] + 1e-10
            assert row["tv"] <= row["switch"] + 1e-10
            assert sum(Fraction(w) for _, _, w in row["terms"]) == 0


def test_equal_mass_replacement_fails(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from contrast_plan import validate_panel

    panel = [{"case_id": "a"}, {"case_id": "b"}]
    config = {"methods": {"rule": None}, "seeds": [13]}
    row = dict(case="a", method="rule", seed=13)
    with pytest.raises(ValueError, match="duplicate"):
        validate_panel([row, row], panel, config)
    with pytest.raises(ValueError, match="incomplete"):
        validate_panel([row], panel, config)


@pytest.mark.parametrize(
    "bad", [{}, {"o0": "1", "o1": "1"}, {"o0": "0.99"}, {"o0": "4"}, {"o0": "NaN"}, {"o00": "1"}]
)
def test_malformed_payment_rejected_even_if_qualified(monkeypatch, bad):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from contrast_plan import validate_cash

    case = dict(costs=["1", "1"], budget="3")
    with pytest.raises(ValueError):
        validate_cash(dict(qualified=True, sellers=1, mask=1, receipts=bad), case)
    validate_cash(dict(qualified=True, sellers=1, mask=1, receipts={"o0": "1"}), case)


def test_example_buyer_pays_asks_and_protects_largest(monkeypatch):
    from decimal import Decimal

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from example_buyer import buy

    costs = list(map(Decimal, ["1", "2", "1"]))
    assert buy([5, 6, 1], costs, Decimal("3.30")) == {0: Decimal(1), 1: Decimal("2.3")}
    assert buy([5, 6, 1], costs, Decimal("0.90")) == {}


def test_matched_supplier_scale_replay(monkeypatch):
    import json
    from math import comb

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from scale_replay import summarize

    outputs = Path(__file__).resolve().parents[1] / "outputs" / "transfer_checks_v1"
    if not outputs.exists():
        outputs = Path(__file__).resolve().parents[3] / "studies" / "transfer_checks_v1"
    rows = list(map(json.loads, (outputs / "scale_records.jsonl").read_text().splitlines()))
    assert len(rows) == 1248
    assert len(
        {
            (r["dataset_family"], r["seed"], r["platform"], r["price_mode"], r["mode"], r["n"])
            for r in rows
        }
    ) == len(rows)
    for row in rows:
        pairs = comb(row["n"], 2)
        assert sum(v for _, _, v, _, _ in row["counts"]) == pairs
        recovered = sum(v * (x - y) for a, b, v, x, y in row["counts"]) * 100 / pairs
        assert recovered == pytest.approx(row["gap"])
        assert abs(recovered) <= row["switch"] + 1e-10
    assert summarize(rows) == json.loads((outputs / "scale_result.json").read_text())
