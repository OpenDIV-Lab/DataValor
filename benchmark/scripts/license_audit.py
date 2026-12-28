"""Hold a purchase fixed and change which validation observations price it."""

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd
from linked_market import RULES, account, build_registry, clear, paired, prices, value


def decisions(cfg, banks, halves):
    registry = build_registry()
    for key, v in sorted(banks.items()):
        left, right = halves[key]
        if any(len(side) != 64 or not all(0 <= x <= 1 for x in side) for side in [left, right]):
            raise ValueError("invalid validation halves")
        for i, (select, other) in enumerate([(left, right), (right, left)]):
            choices = value(dict(v, validation=select), registry)["choices"]
            for rule, mask in choices.items():
                for pricing, t in [("same", select), ("separate", other)]:
                    gain = t[mask] - t[0]
                    for scale in cfg["price_scales"]:
                        case = prices(cfg, gain, 1, scale)
                        for name in cfg["traders"]:
                            method = registry.create(name)
                            count = cfg["lotteries"] if method.spec.stochastic else 1
                            outcomes = []
                            for j in range(count):
                                seed = int(
                                    hashlib.sha256(f"{key}:{scale}:{j}".encode()).hexdigest()[:8],
                                    16,
                                )
                                outcomes.append(clear(method, case, seed))
                            yield (
                                key,
                                v["source"],
                                i,
                                mask,
                                rule,
                                pricing,
                                gain,
                                scale,
                                name,
                                case,
                                outcomes,
                            )


def report(cfg, root):
    banks, halves = [
        json.loads((root / (n + ".json")).read_text()) for n in ("validation", "halves")
    ]
    if set(banks) != set(halves):
        raise ValueError("bank mismatch")
    orders = list(decisions(cfg, banks, halves))
    tests = json.loads((root / "test.json").read_text())
    rows = []
    for key, source, half, mask, rule, pricing, gain, scale, name, case, draws in orders:
        t = tests[key]
        actual = prices(cfg, t[mask] - t[0], 1, scale)
        values = [account(draw, case, actual) for draw in draws]
        metrics = [sum(x) / len(x) for x in zip(*values, strict=True)]
        rows.append(
            [
                source,
                key,
                half,
                mask,
                rule,
                pricing,
                scale,
                name,
                100 * gain,
                100 * (t[mask] - t[0]),
                *metrics,
            ]
        )
    data = pd.DataFrame(
        rows,
        columns="source key half mask rule pricing scale trader gain test_gain matches forecast realized optimum revenue bid_loss test_loss seller_loss deficit negative_market".split(),
    )
    if data.groupby(["key", "half", "rule"])["mask"].nunique().max() != 1:
        raise ValueError("purchase changed")
    results = {}
    for (rule, name), table in data.groupby(["rule", "trader"]):
        cell = {}
        for price, subset in table.groupby("pricing"):
            means = subset.groupby("source").mean(numeric_only=True).mean()
            cell[price] = {
                k: float(means[k])
                for k in [
                    "gain",
                    "test_gain",
                    "realized",
                    "matches",
                    "test_loss",
                    "negative_market",
                ]
            }
            cell[price]["loss_share"] = (
                float(means.test_loss / means.matches) if means.matches else None
            )
        for metric in ["gain", "realized", "test_loss"]:
            m = table.groupby(["source", "pricing"])[metric].mean().unstack()
            cell[metric + "_difference"] = paired(m.same - m.separate)
            if rule == "rows" and abs(m.same - m.separate).max() > 1e-10:
                raise ValueError("fixed-choice negative control failed")
        results[rule + "-" + name] = cell
    if len(results) != len(RULES) * len(cfg["traders"]):
        raise ValueError("incomplete study")
    return results, data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("root", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    results, data = report(json.loads(args.config.read_text()), args.root)
    for name, content in [
        ("pricing.json", json.dumps(results, indent=2, allow_nan=False) + "\n"),
        ("pricing.csv", data.to_csv(index=False)),
    ]:
        file = args.root / name
        if args.verify:
            if file.read_text() != content:
                raise ValueError(name)
        else:
            file.write_text(content)
    print(len(data), "paired pricing rows")
