"""Replay original procurement decisions on new, preassigned date and task pairs."""

import json
import sys
from collections import defaultdict
from math import comb
from pathlib import Path
from statistics import mean

from datamechbench.market_contract import payment_totals
from datamechbench.registry import validate_output
from datamechbench.runner import build_registry
from datamechbench.settings.heldout import make_heldout_procurement_cases


class ValidationGame:
    owner_ids = tuple(f"o{i}" for i in range(8))

    def __init__(self, table):
        if len(table) != 256:
            raise ValueError("missing coalitions")
        self.values = table

    def utility_for_owners(self, owners):
        return self.values[sum(1 << int(k[1:]) for k in set(owners))]


def sign(x):
    w = sum(a > 1e-12 for a in x)
    losses = sum(a < -1e-12 for a in x)
    n = w + losses
    return dict(
        effect=mean(x),
        positive=w,
        negative=losses,
        ties=len(x) - n,
        p=min(1, 2 * sum(comb(n, j) for j in range(min(w, losses) + 1)) / 2**n),
    )


def replay(root):
    folder = root / "audit_v1"
    plan = json.loads((folder / "bridge_plan.json").read_text())
    prices = json.loads((folder / "award_counts.json").read_text())["costs"]
    tasks = defaultdict(list)
    for path in sorted(
        (root / "independent_holdout_v1/selection/games").glob("*--iid--logistic.json")
    ):
        g = json.loads(path.read_text())
        if g["dataset_family"] not in plan["exclude"]:
            tasks[g["dataset_family"]].append(g)
    if len(tasks) != 10 or {len(x) for x in tasks.values()} != {3}:
        raise ValueError("panel")
    reg = build_registry()
    names = ["generalized_proportional_share", "cgl_randomized", "jt_deterministic_eom"]
    cases = []
    summary = {}
    for source, day in zip(sorted(tasks), plan["dates"], strict=True):
        costs = dict(zip(ValidationGame.owner_ids, prices[day]["values"], strict=True))
        ratios = defaultdict(list)
        for g in tasks[source]:
            game = ValidationGame(g["validation_utility"])
            for c in make_heldout_procurement_cases({source: game}, {day: costs}):
                opt = c.metadata["exact_opt_utility"]
                if opt <= 0:
                    raise ValueError("zero optimum")
                for name in names:
                    method = reg.create(name)
                    for seed in plan["seeds"] if method.spec.stochastic else plan["seeds"][:1]:
                        out = method.allocate(c.public, seed)
                        validate_output(method.spec, c.public, out)
                        _, paid = payment_totals(out)
                        if (
                            set(paid) != set(out.selected_ids)
                            or sum(paid.values()) > c.public.budget
                            or any(paid[k] < c.true_costs[k] for k in paid)
                        ):
                            raise ValueError("constraint")
                        ratio = game.utility_for_owners(out.selected_ids) / opt
                        ratios[name].append(ratio)
                        cases.append(
                            dict(
                                source=source,
                                date=day,
                                split=g["split_seed"],
                                budget=str(c.public.budget),
                                method=name,
                                seed=seed,
                                receipts={k: str(v) for k, v in paid.items()},
                                ratio=ratio,
                                opt=opt,
                            )
                        )
        summary[source] = {k: mean(v) for k, v in ratios.items()}
    contrasts = {k: sign([r[k] - r[names[0]] for r in summary.values()]) for k in names[1:]}
    a, b = sorted(contrasts.values(), key=lambda r: r["p"])
    a["holm"] = min(1, 2 * a["p"])
    b["holm"] = max(a["holm"], b["p"])
    return dict(contrasts=contrasts, runs=len(cases), blocks=summary, rows=cases)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    result = replay(root)
    path = root / "audit_v1/bridge_results.json"
    if "--verify" in sys.argv:
        if json.loads(path.read_text()) != result:
            raise ValueError("bridge mismatch")
    else:
        path.write_text(json.dumps(result, indent=2) + "\n")
