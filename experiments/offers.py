"""Build the baskets of a made-up offer from its short description in a validation set.

An offer is {"shape", "products", "mw", "prices", ...}. `prices` has one price per product. Units and
order ids all start with "TEST", so they cannot clash with real ones.
"""
from __future__ import annotations

from datetime import date, timedelta

from eac.data.neso import day_start_utc
from eac.engine.schema import SERVICE_OF

UNIT = "TEST"


def baskets(offer: dict, day: date) -> list[dict]:
    products, mw, price = offer["products"], offer["mw"], dict(zip(offer["products"], offer["prices"]))
    first = offer.get("first_hour", 0)   # hours after 23:00
    hours = offer.get("hours", 24)
    start = day_start_utc(day)
    out: list[dict] = []

    def add(service: str, at: float, length: float, orders: list[tuple[str, list[tuple[str, float]]]], **tie) -> None:
        s = start + timedelta(hours=at)
        n = len(out)
        out.append({"id": f"{UNIT}-{n}", "unit": UNIT, "service": service,
                    "start": s.isoformat(), "end": (s + timedelta(hours=length)).isoformat(),
                    "orders": [{"id": f"{UNIT}-{n}-{k}", "type": kind,
                                "legs": [{"product": p, "mw": q, "price": price[p]} for p, q in legs]}
                               for k, (kind, legs) in enumerate(orders)], **tie})

    def windows(service: str):
        length = 4 if service == "Response" else 0.5
        return [(first + k * length, length) for k in range(int(hours / length))]

    shape = offer["shape"]
    by_service: dict[str, list[str]] = {}
    for p in products:
        by_service.setdefault(SERVICE_OF[p], []).append(p)
    for service, ps in by_service.items():
        for k, (at, length) in enumerate(windows(service)):
            if shape == "flexible":     # any part of it can be taken
                add(service, at, length, [("PARENT", [(ps[0], 0)]), ("CHILD", [(p, mw) for p in ps])])
            elif shape == "either":     # one capacity, best product wins
                add(service, at, length, [("PARENT", [(ps[0], 0)])] + [("SUBSTITUTABLECHILD", [(p, mw)]) for p in ps])
            elif shape == "block":      # each window whole or not at all
                add(service, at, length, [("PARENT", [(p, mw) for p in ps])])
            elif shape == "loop":       # all windows or none
                add(service, at, length, [("PARENT", [(p, mw) for p in ps])], loop_family=UNIT)
            elif shape in ("run", "flexible run"):   # Slow Reserve: consecutive windows with a minimum
                whole = shape == "run"
                add(service, at, length, [("PARENT", [(p, mw if whole else 0) for p in ps])] +
                    ([] if whole else [("CHILD", [(p, mw) for p in ps])]),
                    flexible_group=UNIT, min_windows=offer["min_windows"])
            else:
                raise ValueError(f"unknown shape {shape}")
    return out
