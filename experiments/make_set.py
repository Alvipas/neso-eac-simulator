"""Draw a validation set. Run once per version: a published set is never changed, make the next one.

    uv run python experiments/make_set.py experiments/sets/v2.json
"""
from __future__ import annotations

import json
import random
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

from eac.data.convert import convert
from eac.data.neso import load
from eac.engine.schema import SERVICE_OF

# Version 1 has two halves with the same mix of periods: rules are tuned on one and judged on the other.
# Version 2 is for judging only. Its days were drawn at random by period, half of them since Slow Reserve joined.
SETS = {
    "v1": (20261230, [
        ("tune", "response-reserve", "2023-12-10"), ("test", "response-reserve", "2024-10-01"),
        ("test", "balancing-reserve", "2024-10-25"),
        ("tune", "response-reserve", "2025-01-21"), ("test", "response-reserve", "2025-06-09"),
        ("tune", "response-reserve", "2025-11-09"), ("test", "response-reserve", "2026-02-19"),
        ("tune", "response-reserve", "2026-05-28"), ("test", "response-reserve", "2026-08-20"),
        ("tune", "response-reserve", "2026-11-04")]),
    "v2": (20261231, [("test", "response-reserve", day) for day in (
        "2024-04-16", "2025-08-20", "2025-11-17", "2025-11-22", "2026-04-16",
        "2026-04-24", "2026-08-23", "2026-12-11")]),
}
RESPONSE, QUICK, BALANCING, SLOW = "Response", "Quick Reserve", "Balancing Reserve", "Slow Reserve"
SHAPES = {   # service(s) -> possible offers
    RESPONSE: [("flexible", ["DCL"], 4), ("flexible", ["DCL", "DCH"], 24), ("either", ["DCL", "DCH", "DML", "DMH"], 24),
               ("block", ["DRL", "DRH"], 24), ("block", ["DCH"], 4), ("flexible", ["DMH"], 24)],
    QUICK: [("flexible", ["PQR"], 24), ("loop", ["PQR"], 4), ("flexible", ["NQR"], 24), ("block", ["PQR"], 24)],
    BALANCING: [("loop", ["PBR"], 12), ("flexible", ["PBR"], 24), ("loop", ["PBR"], 24), ("block", ["PBR"], 8)],
    SLOW: [("run", ["PSR"], 24), ("flexible run", ["PSR"], 24), ("run", ["PSR"], 12)],
    "all": [("either", ["DCL", "DCH", "PQR"], 24)],
}
SIZES = {RESPONSE: (5, 20, 50, 100), QUICK: (5, 25, 80, 300), BALANCING: (5, 40, 100, 300), SLOW: (5, 50, 100, 300),
         "all": (10, 30, 50, 100)}
FLOOR = {RESPONSE: -20.0}


def draw(name: str) -> dict:
    seed, days = SETS[name]
    rng = random.Random(seed)
    offers, units = [], []
    for half, market, day in days:
        raw = load(date.fromisoformat(day), market)
        request, pub = convert(raw)
        mean = defaultdict(list)
        for (p, _), v in pub.price.items():
            mean[p].append(v)
        mean = {p: sum(v) / len(v) for p, v in mean.items()}
        services = sorted({SERVICE_OF[p] for p in mean if any(q > 0 for (x, _), q in pub.cleared.items() if x == p)})
        kinds = services + (["all"] if QUICK in services else [])
        # Four offers a day: every service in turn, one of each size, priced around that day's average.
        rng.shuffle(kinds)
        sizes, levels = [0, 1, 2, 3], [-0.6, -0.2, 0.0, 0.4]
        rng.shuffle(sizes)
        rng.shuffle(levels)
        for n in range(4):
            kind = kinds[n % len(kinds)]
            shape, products, hours = rng.choice(SHAPES[kind])
            products = [p for p in products if p in mean]
            prices = [round(max(FLOOR.get(SERVICE_OF[p], 0.0), mean[p] + levels[n] * max(1.0, abs(mean[p]))), 2) for p in products]
            step = 4 if RESPONSE in (kind, SERVICE_OF[products[0]]) else 1
            offer = {"id": f"{day}-{n + 1}", "half": half, "market": market, "day": day, "shape": shape,
                     "products": products, "mw": SIZES[kind][sizes[n]], "prices": prices, "hours": hours,
                     "first_hour": rng.randrange(0, 24 - hours + 1, step)}
            if "run" in shape:
                offer["min_windows"] = rng.choice((4, 8, 12))
            offers.append(offer)
        units += real_units(rng, half, market, day, request, pub)
    return {"version": int(name[1:]), "offers": offers, "units": units}


def real_units(rng, half, market, day, request, pub) -> list[dict]:
    """Three units that really took part, with what NESO gave them: two winners and a loser."""
    won: dict[str, dict] = {}
    for b in request["baskets"]:
        h = 4 if b["service"] == RESPONSE else 0.5
        u = won.setdefault(b["unit"], {"mwh": 0.0, "revenue": 0.0, "services": set(), "size": 0.0})
        u["services"].add(b["service"])
        for o in b["orders"]:
            for leg in o["legs"]:
                q = pub.sell_mw[o["id"]][leg["product"]] * h
                u["mwh"] += q
                u["revenue"] += q * pub.price[leg["product"], b["start"]]
    winners = sorted(u for u, w in won.items() if w["mwh"] > 0)
    losers = sorted(u for u, w in won.items() if w["mwh"] == 0)
    picked = rng.sample(winners, 2) + (rng.sample(losers, 1) if losers else [])
    return [{"id": f"{day}-{u}", "half": half, "market": market, "day": day, "unit": u,
             "services": sorted(won[u]["services"]), "published_mwh": round(won[u]["mwh"], 1),
             "published_revenue": round(won[u]["revenue"], 2)} for u in picked]


if __name__ == "__main__":
    out = Path(sys.argv[1])
    if out.exists():
        sys.exit(f"{out} exists. Published sets are frozen: write the next version instead.")
    data = draw(out.stem)
    lines = lambda rows: ",\n".join("  " + json.dumps(r) for r in rows)
    out.write_text(f'{{"version": {data["version"]},\n "offers": [\n' + lines(data["offers"]) + '\n ],\n "units": [\n' + lines(data["units"]) + "\n ]\n}\n",
                   encoding="utf-8")
    print(f"{len(data['offers'])} offers and {len(data['units'])} units written to {out}")
