"""The same questions as `whatif`, answered in seconds from a result that is already known: NESO's.

Only the offer and the choices that cost little to change are decided again (engine/local.py). How
close it comes to a full clearing: docs/single-offer.md."""
from __future__ import annotations

import time

from ..engine import Options, Request, Response
from ..engine.book import Book
from ..engine.clear import respond
from ..engine.local import LocalModel
from ..engine.prices import solve_prices
from ..engine.schema import Basket
from .whatif import UnitResult, edit, report, shares, unit_results, units_of, with_baskets, with_price

SECONDS = 25.0


def _together(req: Request, add, remove_units) -> tuple[Request, set[int], set[int]]:
    """One auction with the baskets that leave and those that come, and the positions of both."""
    edit(req, add, remove_units)  # refuses mistakes
    new = [b if isinstance(b, Basket) else Basket.model_validate(b) for b in add]
    if remove_units:  # new baskets may reuse the ids of those they replace
        tag = lambda v: None if v is None else f"{v} (new)"
        new = [b.model_copy(update={
            "id": tag(b.id), "loop_family": tag(b.loop_family), "flexible_group": tag(b.flexible_group),
            "orders": [o.model_copy(update={"id": tag(o.id)}) for o in b.orders]}) for b in new]
    n = len(req.baskets)
    return (with_baskets(req, req.baskets, new), set(range(n, n + len(new))),
            {i for i, b in enumerate(req.baskets) if b.unit in set(remove_units)})


def _run(req: Request, known: dict[str, float], add, remove_units, options: Options, better_known: bool):
    """Before and after. `better_known`: `known` is an earlier `before`, which needs no more work."""
    t0 = time.perf_counter()
    both, added, removed = _together(req, add, remove_units)
    book = Book(both)
    m = LocalModel(book, known, added, removed, options.threads)
    before = m.known if better_known else m.improve(m.known, False, 0.2 * options.time_limit)[-1]
    start = m.without(before, m.gone) if removed else before
    steps = m.improve(start, True, 0.65 * options.time_limit)
    after = m.read(steps[-1])
    if not better_known:
        # What the second run improved elsewhere is not an effect of the offers: give it to the first.
        again = m.restored(steps[-1], before)
        if again is not None:
            again = m.improve(again, False, 0.15 * options.time_limit)[-1]
            if m.welfare(again) > m.welfare(before):
                before = again

    notes = list(req.notes)
    if m.repaired:
        notes.append(f"{len(m.repaired)} baskets of the known result break a rule and were decided again")

    def response(vol) -> Response:
        prices = solve_prices(book, vol.sell, vol.buy)
        if prices.conflicts:
            notes.append("prices above the limit of buy orders that may not lose money: clear the auction in full")
        return respond(book, vol, prices, notes, 0, time.perf_counter() - t0)

    return both, response(m.read(before)), response(after), [m.read(x) for x in steps[1:]]


def simulate(req: Request, known: dict[str, float], add=(), remove_units=(), options: Options | None = None) -> dict:
    """The report of `whatif.simulate`. `known` is NESO's result: order id -> accepted share.
    The time limit covers the solver; loading and building a large auction adds a few seconds."""
    options = options or Options(time_limit=SECONDS)
    both, before, after, _ = _run(req, known, add, remove_units, options, False)
    return {**report(both, before, both, after, units_of(add) | set(remove_units)), "method": "quick"}


def sweep(req: Request, known: dict[str, float], baskets: list[dict], shifts: list[float], remove_units=(),
          options: Options | None = None) -> list[dict]:
    """The result of the same offers at several price levels. The auction without them is solved once."""
    options = options or Options(time_limit=SECONDS)
    rows, units = [], units_of(baskets)
    for n, s in enumerate(shifts):
        both, before, after, _ = _run(req, known, with_price(baskets, s), remove_units, options, n > 0)
        if n == 0:
            known = shares(before)
        r = unit_results(both, after)
        mine = [r.get(u, UnitResult()) for u in units]
        rows.append({"shift": s, "mwh": round(sum(m.mwh for m in mine), 1),
                     "revenue": round(sum(m.revenue for m in mine), 2)})
    return rows
