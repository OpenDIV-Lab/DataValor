"""Compare payment redistribution at each budget using supplied fallback scores."""

import json
import sys
from pathlib import Path

from payment_decomposition import decompose


def main(study, checks):
    path = checks / "majority_scores.json"
    if not path.exists():
        from fallback_sensitivity import majority_scores

        scores = majority_scores(study)
        path.write_text(json.dumps([[k[0], k[1], v] for k, v in sorted(scores.items())], indent=2))
    fallback = {(family, seed): score for family, seed, score in json.loads(path.read_text())}
    return {
        n: decompose(study, checks, f, fallback)
        for n, f in [("15", "core.jsonl"), ("35", "core35.jsonl"), ("65", "core65.jsonl")]
    }


if __name__ == "__main__":
    print(json.dumps(main(*map(Path, sys.argv[1:])), indent=2))
