"""Exact exposure to any number of perfect copies under top-k Banzhaf purchases."""

import json
import sys
from fractions import Fraction as F
from pathlib import Path
from statistics import mean

from receipt_sensitivity import hits, marginals


def payout(b, d, i, m, k):
    # Scores scaled by 2^(m-1) and by the number of original marginal terms.
    if m < 1 or not 1 <= k <= len(b):
        raise ValueError("invalid count")
    scale = 1 << (m - 1)
    other = [scale * (score + d[i][j]) - d[i][j] for j, score in enumerate(b) if j != i]
    above = sum(x > b[i] for x in other)
    tied = sum(x == b[i] for x in other)
    return F(m * min(max(k - above, 0), m + tied), m + tied)


def certificate(b, d, i, k, fee=F(0)):
    if fee < 0:
        raise ValueError("nonnegative per-copy fee required")
    # Past this point the sign of each nonconstant affine gap is fixed.
    limit = 1 + max(abs(b[i] + d[i][j]).bit_length() for j in range(len(b)) if j != i)
    stop = max(k, limit)
    fixed = sum(
        1
        for j in range(len(b))
        if j != i and (b[j] + d[i][j] > 0 or (b[j] + d[i][j] == 0 and b[i] + d[i][j] < 0))
    )
    tied = sum(1 for j in range(len(b)) if j != i and b[j] + d[i][j] == 0 and b[i] + d[i][j] == 0)
    remaining = max(0, k - fixed)
    if fee:
        # Marginal revenue on the tail decreases. Binary search its crossing.
        def rising(m):
            return F(remaining * tied, (m + tied) * (m + tied + 1)) > fee

        lo = hi = stop
        while rising(hi):
            hi *= 2
        while lo < hi:
            mid = (lo + hi) // 2
            if rising(mid):
                lo = mid + 1
            else:
                hi = mid
        tail = F(remaining * lo, lo + tied) - (lo - 1) * fee
        witness = lo
    else:
        tail = F(remaining)
        witness = None if remaining and tied else stop
    value, index = max(
        ((payout(b, d, i, m, k) - (m - 1) * fee, m) for m in range(1, stop + 1)), key=lambda z: z[0]
    )
    if tail > value:
        value, index = tail, witness
    return value - payout(b, d, i, 1, k), index, stop


def run(root):
    data = json.loads((root / "uci_games.json").read_text())
    result = []
    for key, g in data.items():
        n = g["n"]
        b, d = marginals(hits(g["validation"], 4 * n // 5 - 3 * n // 5))
        for i in range(6):
            base = payout(b, d, i, 1, 3)
            two = payout(b, d, i, 2, 3) - base
            gain, m, bound = certificate(b, d, i, 3)
            # A public-score heuristic ignores changes to rivals after duplication.
            rival = sorted((v for j, v in enumerate(b) if j != i), reverse=True)
            policy = b[i] > 2 * rival[1]
            result.append(
                dict(
                    game=key,
                    owner=i,
                    twice=str(two),
                    select=policy,
                    gain=str(gain),
                    at=m,
                    stable_from=bound,
                    paid=[str(certificate(b, d, i, 3, c)[0]) for c in (F(1, 4), F(1, 2), F(1))],
                )
            )
    return dict(
        opportunities=len(result),
        two=sum(F(r["twice"]) > 0 for r in result),
        any=sum(F(r["gain"]) > 0 for r in result),
        extra=sum(F(r["gain"]) > 0 and F(r["twice"]) <= 0 for r in result),
        unattained=sum(r["at"] is None for r in result),
        limit=max(r["stable_from"] for r in result),
        fees=[sum(F(r["paid"][j]) > 0 for r in result) for j in range(3)],
        selected=sum(r["select"] for r in result),
        wins=sum(r["select"] and F(r["twice"]) > 0 for r in result),
        losses=sum(r["select"] and F(r["twice"]) < 0 for r in result),
        policy_mean=float(mean(F(r["twice"]) * r["select"] for r in result)),
        by_source={
            s: float(
                mean(F(r["twice"]) * r["select"] for r in result if r["game"].split("-")[0] == s)
            )
            for s in sorted({key.split("-")[0] for key in data})
        },
        rows=result,
    )


if __name__ == "__main__":
    root = Path(sys.argv[1]) / "audit_v1"
    dest = root / "copy_bounds.json"
    payload = json.dumps(run(root), indent=2) + "\n"
    if "--verify" in sys.argv:
        if dest.read_text() != payload:
            raise ValueError("certificate mismatch")
    else:
        dest.write_text(payload)
