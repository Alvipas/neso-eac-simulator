"""Put offers into a past auction and clear it again.

The change is judged against our own clearing of the untouched auction, not against NESO's result. A
large auction has many solutions of almost equal worth, with different prices, so two independent runs
would differ even without a change. Each run therefore starts from the other's solution.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from ..engine import Options, Request, Response, clear
from ..engine.schema import Basket


def edit(req: Request, add: list[Basket | dict] = (), remove_units: list[str] = ()) -> Request:
    """A copy of the auction without the baskets of `remove_units` and with `add`.
    To replace a unit's offers, name it in `remove_units` and give its new baskets in `add`."""
    known = {b.unit for b in req.baskets}
    for u in remove_units:
        if u not in known:
            raise ValueError(f"unit {u} made no offers in this auction")
    new = [b if isinstance(b, Basket) else Basket.model_validate(b) for b in add]
    clash = {b.unit for b in new} & (known - set(remove_units))
    if clash:
        raise ValueError(f"{', '.join(sorted(clash))} already has offers in this auction: "
                         "remove them too, or use another unit name")
    windows = {(b.product, b.start, b.end) for b in req.buy_orders}
    for b in new:
        for o in b.orders:
            for leg in o.legs:
                if (leg.product, b.start, b.end) not in windows:
                    raise ValueError(f"basket {b.id}: this auction buys no {leg.product} from {b.start:%Y-%m-%d %H:%M} "
                                     f"to {b.end:%H:%M} UTC")
    return with_baskets(req, [b for b in req.baskets if b.unit not in set(remove_units)], new)


def with_baskets(req: Request, kept: list[Basket], new: list[Basket]) -> Request:
    """Both lists are valid on their own; what can still go wrong is an id used twice."""
    for what, ids in (("basket", lambda b: [b.id]), ("sell order", lambda b: [o.id for o in b.orders])):
        seen = {i for b in kept for i in ids(b)}
        for i in (i for b in new for i in ids(b)):
            if i in seen:
                raise ValueError(f"{what} id {i} appears more than once")
            seen.add(i)
    return req.model_copy(update={"baskets": kept + new})


@dataclass
class UnitResult:
    mwh: float = 0.0        # MW x hours sold
    revenue: float = 0.0    # GBP
    surplus: float = 0.0    # GBP above what was asked
    mw: dict[str, dict[str, float]] = field(default_factory=dict)  # product -> window start -> MW


def unit_results(req: Request, res: Response) -> dict[str, UnitResult]:
    price = {(p.product, p.start): p.price for p in res.prices}
    sold = {o.order_id: o.mw for o in res.accepted}
    out: dict[str, UnitResult] = defaultdict(UnitResult)
    for b in req.baskets:
        u = out[b.unit]
        for o in b.orders:
            for leg in o.legs:
                mw = sold.get(o.id, {}).get(leg.product, 0.0)
                if mw:
                    p = price[leg.product, b.start]
                    u.mwh += mw * b.hours
                    u.revenue += mw * b.hours * p
                    u.surplus += mw * b.hours * (p - leg.price)
                    at = u.mw.setdefault(leg.product, {})
                    key = f"{b.start:%Y-%m-%dT%H:%MZ}"
                    at[key] = at.get(key, 0.0) + mw
    return dict(out)


def shares(res: Response) -> dict[str, float]:
    return {o.order_id: o.ratio for o in res.accepted}


def simulate(req: Request, add=(), remove_units=(), options: Options | None = None,
             baseline: Response | None = None) -> dict:
    """Clear the whole auction with and without the change. Returns a JSON-ready report.
    `baseline` saves the first run when several changes are tried on one auction.
    `quick.simulate` gives nearly the same answer much sooner when NESO's result is known."""
    changed = edit(req, add, remove_units)
    options = options or Options()
    before = baseline or clear(req, options)
    after = clear(changed, options, shares(before))
    if before.solver.status != "optimal" or after.solver.status != "optimal":
        # What the second run improved elsewhere is not an effect of the offers: give it to the first.
        half = options.model_copy(update={"time_limit": options.time_limit / 2})
        again = clear(req, half, shares(after))
        if again.solver.welfare > before.solver.welfare:
            before = again
    return report(req, before, changed, after, units_of(add) | set(remove_units))


def units_of(add) -> set[str]:
    return {b.unit if isinstance(b, Basket) else b["unit"] for b in add}


def report(req: Request, before: Response, changed: Request, after: Response, units: set[str]) -> dict:
    was, now = unit_results(req, before), unit_results(changed, after)
    mine = sorted(units)
    old = {(p.product, p.start): p for p in before.prices}
    moves = [{"product": p.product, "start": f"{p.start:%Y-%m-%dT%H:%MZ}", "before": old[p.product, p.start].price,
              "after": p.price, "change": round(p.price - old[p.product, p.start].price, 2)}
             for p in after.prices if abs(p.price - old[p.product, p.start].price) > 0.005]
    others = [(u, now.get(u, UnitResult()).mwh - was.get(u, UnitResult()).mwh) for u in was.keys() | now.keys()
              if u not in mine]

    def view(r: UnitResult) -> dict:
        return {"mwh": round(r.mwh, 1), "revenue": round(r.revenue, 2), "surplus": round(r.surplus, 2), "mw": r.mw}

    return {
        "auction_id": req.auction_id,
        "units": {u: {"before": view(was.get(u, UnitResult())), "after": view(now.get(u, UnitResult()))} for u in mine},
        "price_changes": sorted(moves, key=lambda m: -abs(m["change"])),
        "procurement_cost": {"before": before.solver.procurement_cost, "after": after.solver.procurement_cost},
        "other_units_mwh": {u: round(d, 1) for u, d in sorted(others, key=lambda x: -abs(x[1])) if abs(d) > 0.05},
        "solver": {"before": before.solver.model_dump(), "after": after.solver.model_dump()},
        # Below this the difference between the two runs may be solver tolerance rather than the offers.
        "welfare_tolerance": round(before.solver.bound - before.solver.welfare + after.solver.bound - after.solver.welfare, 2),
        "notes": list(dict.fromkeys(before.notes + after.notes)),
    }


def with_price(baskets: list[dict], shift: float) -> list[dict]:
    """The same baskets with every price moved by `shift` GBP/MW/h."""
    return [{**b, "orders": [{**o, "legs": [{**leg, "price": round(leg["price"] + shift, 2)} for leg in o["legs"]]}
                             for o in b["orders"]]} for b in baskets]


def sweep(req: Request, baskets: list[dict], shifts: list[float], remove_units=(),
          options: Options | None = None) -> list[dict]:
    """The result of the same offers at several price levels."""
    options = options or Options()
    rows, last = [], None
    units = {b["unit"] for b in baskets}
    for s in shifts:
        changed = edit(req, with_price(baskets, s), remove_units)
        res = clear(changed, options, last)
        last = shares(res)
        r = unit_results(changed, res)
        mine = [r[u] for u in units if u in r]
        rows.append({"shift": s, "mwh": round(sum(m.mwh for m in mine), 1),
                     "revenue": round(sum(m.revenue for m in mine), 2)})
    return rows
