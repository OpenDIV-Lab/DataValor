"""Extract unused November buying units from the frozen ChileCompra archive."""

import gzip
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np


def extract(path):
    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    if digest != "89068391f8b43f3041938f248ccfcb878ed0006f012967dc376088fecba408fb":
        raise ValueError("source drift")
    buckets = defaultdict(dict)
    with gzip.open(path) as f:
        for line in f:
            if b"2024-11" not in line:
                continue
            r = json.loads(line)
            month = r["date"][:7]
            if month != "2024-11":
                continue
            buyer = (r.get("buyer") or {}).get("id")
            if not buyer:
                continue
            amounts = [
                a["value"]["amount"]
                for a in r.get("awards", [])
                if a.get("status") == "active"
                and (a.get("value") or {}).get("currency") == "CLP"
                and (a["value"].get("amount") or 0) > 0
            ]
            if amounts:
                buckets[buyer, month][r["ocid"]] = sum(amounts)
    excluded = json.loads((Path(sys.argv[2]) / "audit_v1/agency.json").read_text())["profiles"]
    paired = {}
    for b, m in sorted(buckets):
        if m != "2024-11":
            continue
        x = buckets[b, m]
        if len(x) < 10 or b in excluded:
            continue
        paired[b] = [
            dict(
                count=len(z),
                prices=np.quantile(list(z.values()), (np.arange(8) + 0.5) / 8).tolist(),
            )
            for z in [x]
        ]
    return dict(sha256=digest, profiles=paired)


if __name__ == "__main__":
    print(json.dumps(extract(Path(sys.argv[1])), indent=2))
