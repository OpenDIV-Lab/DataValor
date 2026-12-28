"""Post-hoc learner, reference and license-value sensitivity. All splits fixed."""

import argparse
import gzip
import json
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import numpy as np
from overlap_checks import expand
from overlap_trial import market, read, run_case

here = Path(__file__).resolve().parent


def unpack(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def run(root):
    folder = root / "audit_v1"
    _, games = read(root)
    models = unpack(folder / "overlap_models.json.gz")
    test = unpack(here / "test_hits.json.gz")
    public = unpack(here / "public_hits.json.gz")
    if not set(games) == set(models) == set(test) == set(public):
        raise ValueError("source drift")
    from overlap_trial import __file__ as entry

    cfg = json.loads((Path(entry).resolve().parents[1] / "configs/linked_v1.json").read_text())
    policies = {
        scale: market(
            dict(
                cfg,
                rates=[Decimal(str(scale)) * x for x in cfg["rates"]],
            )
        )
        for scale in (0.5, 1, 2)
    }
    rows = defaultdict(lambda: defaultdict(Counter))
    for key, g in games.items():
        source = key.split("-")[0]
        for ref in ["pool", "public"]:

            def join(part, key=key, ref=ref):
                return (
                    np.stack([models[key][part], test[key][part]], axis=-1)
                    if ref == "pool"
                    else np.asarray(public[key][part])
                )

            base, extra = join("base"), join("extra")
            if base.shape != (256, 3, 2) or extra.shape != (8, 2, 128, 3, 2):
                raise ValueError("shape")
            for i in range(8):
                split = expand(base, extra[i], i)
                for j, learner in enumerate(["3nn", "1nn", "ridge"]):
                    for rule in ("banzhaf", "shapley"):
                        for scale, settle in policies.items():
                            args = (i, rule, False, g["n"], settle)
                            x, _ = run_case(base[:, j], *args)
                            y, _ = run_case(split[:, j], *args)
                            gain = y["receipt"] > x["receipt"]
                            drop = y["accuracy"] < x["accuracy"]
                            worse = y["losses"] > x["losses"]
                            rows[f"{ref}_{learner}_{rule}_{scale}"][source].update(
                                n=1,
                                gain=int(gain),
                                loss=int(y["receipt"] < x["receipt"]),
                                both=y["double"],
                                gain_drop=int(gain and drop),
                                triple=int(gain and drop and worse),
                                change=y["receipt"] - x["receipt"],
                                accuracy=y["accuracy"] - x["accuracy"],
                                sales=y["sales"] - x["sales"],
                                losses=y["losses"] - x["losses"],
                            )
    result = {}

    def fields(row):
        return {
            k: round(float(v) / row["n"] if k in ("accuracy", "change") else float(v), 9)
            for k, v in row.items()
        }

    ref = json.loads((folder / "overlap_results.json").read_text())
    for name, by in rows.items():
        total = Counter()
        if len(by) != 18 or any(r["n"] != 24 for r in by.values()):
            raise ValueError("unbalanced")
        for row in by.values():
            total.update(row)
        result[name] = dict(summary=fields(total), tasks={k: fields(v) for k, v in by.items()})
    for rule in ("banzhaf", "shapley"):
        for src, row in result[f"pool_3nn_{rule}_1"]["tasks"].items():
            base = ref["blocks"][rule + "_50_fixed"][src]
            for k, v in dict(
                gain="gain",
                loss="lost",
                both="double",
                triple="gain_with_both",
                gain_drop="gain_with_test_drop",
                losses="losses",
                sales="sales",
                accuracy="accuracy",
                change="receipt",
            ).items():
                if abs(row[k] - base[v] * (1 if k in ("accuracy", "change") else 24)) > 1e-8:
                    raise ValueError((src, k))
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("--verify", action="store_true")
    args = p.parse_args()
    result = run(args.root)
    out = here / "results.json"
    if args.verify:
        if json.loads(out.read_text()) != result:
            raise ValueError("result drift")
    else:
        out.write_text(json.dumps(result, indent=2) + "\n")
