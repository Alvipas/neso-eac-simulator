"""Clear the days of a set from scratch with the heuristic method, and compare with the full method and NESO.

    uv run python experiments/scratch.py experiments/sets/v2.json
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from reference import auction

from eac.engine import heuristic
from eac.engine.book import Book
from eac.engine.volumes import VolumeModel


def published_welfare(req, accepted) -> float:
    model = VolumeModel(Book(req))
    model._int = np.array(model.integer)
    return float(np.dot(model.cost, model._from_shares(model._highs(0), accepted)))


if __name__ == "__main__":
    path = Path(sys.argv[1])
    ref = json.loads(path.with_name(path.stem + "-reference.json").read_text(encoding="utf-8"))
    print("| Day | Seconds | Welfare less the full method's, £ | Less NESO's, £ |\n|---|---|---|---|")
    for name, day in ref["days"].items():
        req, pub = auction(*name.split(" "))
        t = time.perf_counter()
        res = heuristic.clear(req)
        seconds, w = time.perf_counter() - t, res.solver.welfare
        print(f"| {name} | {seconds:.0f} | {w - day['solver']['welfare']:+,.0f} | {w - published_welfare(req, pub.accepted()):+,.0f} |", flush=True)
