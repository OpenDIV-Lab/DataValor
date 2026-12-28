"""Independent, standard-library audit of the opening case, from hits to buyer losses."""

import gzip
import json
import sys
from decimal import Decimal
from pathlib import Path


def require(condition, field):
    if not condition:
        raise ValueError(field)


def verify(folder):
    trace = json.loads((folder / "overlap_trace.json").read_text())
    cfg = json.loads((Path(__file__).resolve().parents[1] / "configs/linked_v1.json").read_text())
    with gzip.open(folder / "overlap_games.json.gz") as stream:
        game = json.load(stream)[trace["game"]]
    require(
        (game["n"], trace["game"], trace["owner"], trace["overlap"]) == (306, "43-63102", 4, 50),
        "example",
    )
    base = game["base"]
    first, second = game["partial"]["50"][4]
    rivals = [m for m in range(256) if not m & 16]
    split = dict(enumerate(base))
    for m, a, b in zip(rivals, first, second, strict=True):
        split[m + 16] = a
        split[m + 256] = b
        split[m + 272] = base[m + 16]
    for name, table, n in [("baseline", base, 8), ("split", split, 9)]:
        result = trace[name]
        scores = [
            sum(table[m | 1 << i][0] - table[m][0] for m in range(1 << n) if not m >> i & 1)
            for i in range(n)
        ]
        require(
            scores == result["score_numerators"] and result["denominator"] == 61 * (1 << (n - 1)),
            "marginal contributions",
        )
        ranked = sorted(range(n), key=scores.__getitem__, reverse=True)
        require(scores[ranked[2]] > scores[ranked[3]], "unique cutoff")
        winners = ranked[:3]
        mask = sum(1 << i for i in winners)
        (record,) = result["outcomes"]
        require(
            record["mask"] == mask and record["receipts"] == [[i, 1] for i in sorted(winners)],
            "seller receipts",
        )
        v, t = table[mask]
        require([v, t] == [record["validation"], record["test"]], "hits")
        cash = {b: Decimal(p) for b, _, p in record["payments"] if b.startswith("b")}
        require(
            len(cash) == record["sales"] == len(record["pairs"])
            and set(cash) == {b for b, _ in record["pairs"]},
            "customers",
        )
        print(
            name,
            "winning IDs",
            winners,
            "owner payment",
            len({4, 8}.intersection(winners)),
            "validation",
            v,
            "of 61, test",
            t,
            "of 62",
        )
        losses = 0
        for buyer, p in cash.items():
            value = round(Decimal(max(0, t - base[0][1])) * cfg["rates"][int(buyer[1:])] / 62, 6)
            losses += int(value < p)
            print(" ", buyer, "paid", p, "test value", value, "loss" if value < p else "covered")
        require(losses == record["losses"], "buyer losses")
    left = trace["baseline"]["score_numerators"]
    right = trace["split"]["score_numerators"]
    require(left[4] * 2 == right[4] + right[8], "conservation")
    print("Figure 1 verified from coalition hits and settlement receipts")


if __name__ == "__main__":
    verify(Path(sys.argv[1]) / "audit_v1")
