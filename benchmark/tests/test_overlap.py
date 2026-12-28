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
trial = importlib.import_module("overlap_trial")
check = importlib.import_module("overlap_checks")
games = importlib.import_module("overlap_games")
sys.path.pop(0)


@pytest.mark.parametrize("pct", [0, 50, 90, 100])
def test_union(pct):
    rows = np.arange(23)
    a, b = games.split_rows(rows, pct)
    assert set(a) | set(b) == set(rows)
    assert len(set(a) & set(b)) == 23 * pct // 100


def test_arbitrary_games():
    rng = np.random.default_rng(581)
    base = rng.integers(-500, 500, (256, 2))
    game = dict(base=base, partial={"50": rng.integers(-500, 500, (8, 2, 128, 2))})
    for i in range(8):
        split = trial.expand(game, i, 50)
        assert np.array_equal(split, check.expand(base, game["partial"]["50"][i], i))
        scores = check.scores(split)
        for j, rule in enumerate(("banzhaf", "shapley")):
            assert np.array_equal(scores[j], trial.weights(9, rule) @ split)
        assert np.array_equal(scores[0, i] + scores[0, 8], 2 * check.scores(base)[0, i])


def test_cutoff():
    row = [1] * 9
    assert check.payout(row, 2) == F(2, 3)
    assert len(trial.winners(row, False)) == 84
    assert trial.winners([-1, 0, 1], True) == [4]


def test_blinding():
    game = trial.read(ROOT)[1]["43-63102"]
    table = trial.expand(game, 4, 50)

    def choose():
        return trial.run_case(
            table, 4, "banzhaf", False, 306, lambda v, t: dict(sales=0, losses=0)
        )[1]

    a = choose()
    table[:, 1] = 0
    b = choose()
    assert a["score_numerators"] == b["score_numerators"]
    assert a["outcomes"][0]["mask"] == b["outcomes"][0]["mask"] == 274


def test_trace():
    trace = trial.audit(ROOT, ("43-63102", 4, 50, "banzhaf", "fixed"))
    assert json.loads(json.dumps(trace)) == json.loads(
        (ROOT / "audit_v1/overlap_trace.json").read_text()
    )
    assert trace["change"]["losses"] == 3
    assert trace["change"]["receipt"] == 1


def test_plan_lock(tmp_path):
    (tmp_path / "audit_v1").mkdir()
    (tmp_path / "audit_v1/overlap_plan.json").write_text("{}")
    with pytest.raises(ValueError, match="plan drift"):
        trial.read(tmp_path)


def test_rank_payments():
    sys.path.insert(0, str(BASE / "scripts"))
    try:
        pay = importlib.import_module("payout_design").payment
    finally:
        sys.path.pop(0)
    assert pay([10, 4, 4, 4], "3") == [F(1), F(2, 3), F(2, 3), F(2, 3)]
    assert pay([10, 4, 4, 4], "tiered") == [F(3, 2), F(1, 2), F(1, 2), F(1, 2)]
    assert pay([2, 1, -1], "proportional") == [2, 1, 0]
    assert pay([-2, -1, 0], "proportional") == [1, 1, 1]
    with pytest.raises(ValueError):
        pay([1, 2], "3")
