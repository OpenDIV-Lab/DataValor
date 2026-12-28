"""Replay matched margin assignments in both directions of singleton coverage."""

import json
import sys
from pathlib import Path

from contrast_plan import plan, score


def compare(inputs, receipts, study):
    result = {}
    for direction in ("higher", "lower"):
        r = plan(inputs, receipts, True, margin_order=direction)
        gaps = score(r, study)
        result[direction] = {
            "below_one": r["below_one"],
            "cells": {
                k: dict(switch=v["switch"], tv=v["tv"], gap=gaps[k])
                for k, v in r["comparisons"].items()
            },
        }
    return result


if __name__ == "__main__":
    print(json.dumps(compare(*map(Path, sys.argv[1:])), indent=2))
