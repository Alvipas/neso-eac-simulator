"""The auction: a request in, a response out. No files, no network, no clock but the solver's."""
from __future__ import annotations

import time
from collections import defaultdict

from .book import Book
from .prices import Prices, solve_prices
from .result import (buy_results, order_results, price_results, reasons, round_purchases, round_price,
                     round_sales)
from .schema import Options, Request, Response, SolverInfo
from .volumes import VolumeModel, Volumes


def clear(request: Request | dict, options: Options | dict | None = None,
          start: dict[str, float] | None = None) -> Response:
    """`start` is a known solution to improve on: order id -> accepted share. Ids that this request
    does not have are ignored."""
    t0 = time.perf_counter()
    req = request if isinstance(request, Request) else Request.model_validate(request)
    opt = options if isinstance(options, Options) else Options.model_validate(options or {})
    book = Book(req)
    model = VolumeModel(book)
    notes = list(req.notes)

    if book.blocked:
        groups = sorted({book.baskets[i].flexible_group for i in book.blocked})
        notes.append("these flexible groups cover a linked window only in part, so that part cannot be accepted: "
                     + ", ".join(groups))

    vol = model.solve(opt.time_limit, opt.gap, opt.threads, start)
    prices = solve_prices(book, vol.sell, vol.buy)
    cuts = 0
    # Volumes are chosen without looking at prices. If they need a price above what a buy order may
    # pay, that combination is ruled out and the volumes are chosen again.
    while prices.conflicts and cuts < opt.max_price_cuts:
        for buy_id, baskets in prices.conflicts:
            model.forbid(buy_id, baskets, vol.sell)
        cuts += 1
        vol = model.solve(max(1.0, opt.time_limit / 4), opt.gap, opt.threads)
        prices = solve_prices(book, vol.sell, vol.buy)
    if prices.conflicts:
        notes.append("prices above the limit of buy orders that may not lose money: "
                     + ", ".join(b for b, _ in prices.conflicts))

    return respond(book, vol, prices, notes, cuts, time.perf_counter() - t0)


def respond(book: Book, vol: Volumes, prices: Prices, notes: list[str], cuts: int, seconds: float) -> Response:
    """Round, explain the rejections and put the answer together."""
    mw = round_sales(book, vol.sell)
    cleared: dict = defaultdict(float)
    for b in book.baskets:
        for o in b.orders:
            for p, q in mw.get(o.id, {}).items():
                cleared[p, b.start] += q
    bought = round_purchases(book, vol.buy, cleared)
    final = {k: round_price(p) for k, p in prices.price.items()}
    accepted, rejected = order_results(book, vol.sell, mw, reasons(book, vol.sell, final))
    return Response(
        auction_id=book.req.auction_id, prices=price_results(book, final, cleared), accepted=accepted,
        rejected=rejected, buy_orders=buy_results(book, vol.buy, bought), notes=notes,
        solver=SolverInfo(
            status=vol.status, welfare=round(vol.welfare, 2), bound=round(vol.bound, 2),
            gap=max(0.0, (vol.bound - vol.welfare) / max(1.0, abs(vol.welfare))),
            procurement_cost=round(sum(final[k] * q * book.hours[k] for k, q in cleared.items()), 2),
            price_cuts=cuts, seconds=round(seconds, 2)))
