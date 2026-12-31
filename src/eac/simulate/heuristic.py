"""The same questions as `whatif` and `quick`, answered by local search. See docs/heuristic.md.

`Auction` holds one past auction, and answers one change after another:

    a = Auction(req, pub.accepted())
    a.simulate(offers)              # the report of `whatif.simulate`, with "runs"
    a.sweep(offers, [-2, 0, 2])
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from ..engine import Request, Response
from ..engine.book import Book
from ..engine.clear import respond
from ..engine.heuristic import Effort, Relaxation, Search, Taken, finish, price_notes
from ..engine.prices import solve_prices
from ..engine.schema import Basket
from ..engine.volumes import Volumes
from .whatif import UnitResult, edit, report, unit_results, units_of, with_price

BASE = Effort(cycles=1, tries=1000, seconds=4.0)      # the auction as it was: once
OFFER = Effort(cycles=1, tries=1000, seconds=3.0)     # with the change


class Auction:
    def __init__(self, req: Request, known: dict[str, float], base: Effort = BASE, threads: int = 0):
        """`known` is NESO's result: order id -> accepted share."""
        self.req, self.threads = req, threads
        self.search = Search(Book(req), known)
        with ThreadPoolExecutor(1) as pool:  # while the first chains run
            relaxation = pool.submit(lambda: Relaxation(Book(req)))
            self.book, self.vol, self.taken, _ = self.search.solve(
                req, self.search.taken(known), replace(base, threads=threads), relaxation.result)
        self.relaxation = relaxation.result()
        self._before: Response | None = None

    def _respond(self, book: Book, vol: Volumes, limit: float, t0: float) -> Response:
        vol.bound = max(limit, vol.welfare)
        prices = solve_prices(book, vol.sell, vol.buy)
        return respond(book, vol, prices, list(self.req.notes) + price_notes(prices), 0, time.perf_counter() - t0)

    def _change(self, changed: Request, add, remove_units, effort: Effort):
        new = {b.id for b in changed.baskets[len(changed.baskets) - len(add):]} if add else set()
        offers = Book(self.req.model_copy(update={"baskets": [b for b in changed.baskets if b.id in new]}))
        s = self.search.edit(offers, set(remove_units))
        with ThreadPoolExecutor(1) as pool:
            relaxation = pool.submit(self.relaxation.edit, offers, set(remove_units))
            book, vol, taken, runs = s.solve(self.req, self.taken, replace(effort, threads=self.threads),
                                             relaxation.result, sorted(units_of(add)))
        return book, vol, taken, runs, relaxation.result().bound

    def _learn(self, taken: list[Taken], remove_units) -> None:
        """What the search improved elsewhere is not an effect of the offers: give it to the first side."""
        old, gone = len(self.search.families), set(remove_units)
        back = [t for t in taken if t[0] < old] + [t for t in self.taken if self.search.families[t[0]][1].unit in gone]
        book, vol = finish(self.req, self.search, self.taken, [back],
                           self.relaxation.undecided(self.search, self.taken, 200), 1.0)
        if vol.welfare > self.vol.welfare + 1e-6:
            self.book, self.vol, self.taken, self._before = book, vol, self.search.taken(vol.sell), None

    def simulate(self, add=(), remove_units=(), effort: Effort = OFFER) -> dict:
        """The report of `whatif.simulate`. `runs` says what the offers sold in each of the independent
        searches: if they differ much, the auction has several solutions of nearly equal worth."""
        t0 = time.perf_counter()
        changed = edit(self.req, add, remove_units)
        book, vol, taken, runs, limit = self._change(changed, add, remove_units, effort)
        self._learn(taken, remove_units)
        if self._before is None:
            self._before = self._respond(self.book, self.vol, self.relaxation.bound, t0)
        after = self._respond(book, vol, limit, t0)
        out = report(self.req, self._before, changed, after, units_of(add) | set(remove_units))
        return {**out, "method": "heuristic", "runs": {"count": len(runs), "sold": sum(v > 0.05 for v in runs),
                                                      "mwh": sorted(round(v, 1) for v in runs)}}

    def result(self, add, remove_units=(), effort: Effort = OFFER) -> UnitResult:
        """Only what the offers win, without the report: for sweeps and backtests."""
        changed = edit(self.req, add, remove_units)
        book, vol, _, _, limit = self._change(changed, add, remove_units, effort)
        after = self._respond(book, vol, limit, time.perf_counter())
        mine = units_of(add)
        out = UnitResult()
        for u, r in unit_results(book.req, after).items():
            if u in mine:
                out = UnitResult(out.mwh + r.mwh, out.revenue + r.revenue, out.surplus + r.surplus, {**out.mw, **r.mw})
        return out

    def sweep(self, baskets: list[dict], shifts: list[float], remove_units=(), effort: Effort = OFFER) -> list[dict]:
        """The result of the same offers at several price levels."""
        rows = []
        for shift in shifts:
            r = self.result(with_price(baskets, shift), remove_units, effort)
            rows.append({"shift": shift, "mwh": round(r.mwh, 1), "revenue": round(r.revenue, 2)})
        return rows
