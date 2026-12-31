"""Which orders to accept, by search. See docs/heuristic.md.

A local search in Rust (`search/`, package `eac-search`, optional) finds several good solutions. A small
mixed-integer program then picks the best combination of what they and the relaxation disagree on, with
exact shares. This module hands over the order book and does that second part."""
from __future__ import annotations

import os
import time
from collections import defaultdict
from dataclasses import dataclass

import highspy
import numpy as np

from .book import Book, Family
from .clear import respond
from .prices import Prices, solve_prices
from .schema import SLOT, Basket, Request, Response
from .volumes import VolumeModel, Volumes

try:
    import eac_search
except ImportError:  # the other methods work without it
    eac_search = None

ROUNDING = 4.0  # seconds at most for the first solution of a clearing from scratch
TIE = 0.002  # GBP per MWh for keeping a family of the known solution: breaks ties, and nothing else

Taken = tuple[int, int, int]  # family; for a flexible group also its segments from and to, else 0 and 0


class Unsupported(ValueError):
    """The auction has something that the search does not know."""


def available() -> bool:
    return eac_search is not None


def _need() -> None:
    if eac_search is None:
        raise RuntimeError("the heuristic method needs the package eac-search: see docs/heuristic.md#install")


@dataclass
class Effort:
    """How long to search. Each cycle runs independent chains of random tries from the best solution so far,
    and then solves exactly for the best combination of what they found."""

    cycles: int = 2
    tries: int = 2000      # per chain
    chains: int = 4
    heat: float = 5.0      # GBP: how much worse a solution may be and still be accepted at times
    seconds: float = 4.0   # at most, for the exact step of a cycle
    extra: int = 800       # families left open in the exact step besides those the chains disagree on
    threads: int = 0       # 0: one per chain, as far as there are processor cores
    seed: int = 1


class Search:
    """An auction as the search sees it."""

    def __init__(self, book: Book, known: dict[str, float] | None = None):
        _need()
        for b in book.buys:
            if b.joined_family is not None or b.substitutability_family is not None:
                raise Unsupported(f"buy order {b.id}: the heuristic method does not know joined or substitutable buy orders")
        self.windows = {k: n for n, k in enumerate(book.keys)}
        self.day = min(b.start for b in book.buys)
        self.hours = [book.hours[k] for k in book.keys]
        self.best_bid = dict(book.best_bid)
        bids: list[list[tuple[float, float]]] = [[] for _ in book.keys]
        for b in book.buys:
            if b.mw:
                bids[self.windows[b.product, b.start]].append((b.price * b.hours, b.mw))
        self.units: dict[str, int] = {}
        self.families: list[tuple[Book, Family]] = []
        self.gone: set[int] = set()  # families of units that were taken out
        rows = self._rows(book, known or {})
        self.core = eac_search.Auction(bids, len(self.units), rows)

    def edit(self, book: Book, remove: set[str] = frozenset()) -> "Search":
        """The same auction without the units in `remove` and with the offers in `book`, which has the same windows."""
        new = object.__new__(Search)
        new.__dict__.update(self.__dict__)
        new.units, new.families = dict(self.units), list(self.families)
        new.gone = self.gone | {n for n, (_, f) in enumerate(self.families) if f.unit in remove}
        out = [new.units.pop(u) for u in sorted(remove) if u in new.units]
        rows = new._rows(book, {}, self._size)
        new.core = self.core.edit(out, new._size - self._size, rows)
        return new

    # -- order book ------------------------------------------------------------------------------

    def _rows(self, book: Book, known: dict[str, float], size: int = 0) -> list:
        self._size = size
        rows = []
        for f in book.families:
            if f.unit not in self.units:
                self.units[f.unit] = self._size
                self._size += 1
            flexible = [g for g in f.groups if not g.rigid]
            if flexible and (len(f.groups) > 1 or len(flexible[0].baskets) < len(f.baskets)):
                raise Unsupported(f"unit {f.unit}: the heuristic method does not know flexible groups looped with other baskets")
            if flexible:
                g = flexible[0]
                hopeful = {n for i in g.baskets for n, o in enumerate(book.baskets[i].orders) if self._hopeful(book, [(i, n)])}
                parts = [None if book.blocked & set(seg) else self._part(book, [seg], hopeful) for seg in g.segments]
                least = g.min_windows
            else:
                inside = {i for g in f.groups for i in g.baskets}
                blocks = [[i] for i in f.baskets if i not in inside] + [g.baskets for g in f.groups]
                parts, least = [None if book.blocked & set(f.baskets) else self._part(book, blocks)], 0
            bonus = 0.0
            if known:
                bonus = TIE * sum(known.get(o.id, 0.0) * leg.mw * book.baskets[i].hours
                                  for i in f.baskets for o in book.baskets[i].orders for leg in o.legs if o.id in known)
            rows.append((self.units[f.unit], bonus, least, parts))
            self.families.append((book, f))
        return rows

    def _hopeful(self, book: Book, orders: list[tuple[int, int]]) -> bool:
        """An order that asks more than NESO's best bids can never add welfare."""
        asked = worth = 0.0
        for i, n in orders:
            b = book.baskets[i]
            asked += book.cost(b, b.orders[n])
            worth += book.worth(b, b.orders[n])
        return asked <= worth

    def _part(self, book: Book, blocks: list[list[int]], hopeful: set[int] | None = None):
        """Baskets taken together. In each block, matching orders share one ratio."""
        busy, length, cost = 0, 0, 0.0
        parents: dict[int, float] = defaultdict(float)
        children, tied = [], []
        for ids in blocks:
            bs = [book.baskets[i] for i in ids]
            length += len(ids)
            for b in bs:
                at = int((b.start - self.day) / SLOT)
                busy |= ((1 << int(b.hours * 2)) - 1) << at
            for n, o0 in enumerate(bs[0].orders):
                asked, legs = 0.0, defaultdict(float)
                for b in bs:
                    for leg in b.orders[n].legs:
                        if leg.mw:
                            asked += b.hours * leg.mw * leg.price
                            legs[self.windows[leg.product, b.start]] += leg.mw
                if o0.type == "PARENT":
                    cost += asked
                    for w, mw in legs.items():
                        parents[w] += mw
                elif hopeful is not None:
                    if n in hopeful:
                        tied.append((-1 if o0.type == "CHILD" else ids[0], asked, list(legs.items())))
                elif legs and self._hopeful(book, [(i, n) for i in ids]):
                    if o0.type == "CHILD" and len(legs) == 1:
                        (w, mw), = legs.items()
                        children.append((w, asked / mw, mw))
                    else:
                        tied.append((-1 if o0.type == "CHILD" else ids[0], asked, list(legs.items())))
        return busy, length, cost, list(parents.items()), children, tied

    # -- solutions -------------------------------------------------------------------------------

    def taken(self, shares: dict[str, float]) -> list[Taken]:
        """The families that a solution (order id -> accepted share) takes."""
        out = []
        for n, (book, f) in enumerate(self.families):
            if n in self.gone:
                continue
            on = [any(o.type == "PARENT" and shares.get(o.id, 0.0) > 0.5 for o in book.baskets[i].orders) for i in f.baskets]
            if not any(on):
                continue
            flexible = next((g for g in f.groups if not g.rigid), None)
            if flexible is None:
                out.append((n, 0, 0))
            else:
                on_at = dict(zip(f.baskets, on))
                run = [k for k, seg in enumerate(flexible.segments) if any(on_at[i] for i in seg)]
                out.append((n, run[0], run[-1] + 1))
        return out

    def baskets(self, taken: list[Taken]) -> list[Basket]:
        out = []
        for n, lo, hi in taken:
            book, f = self.families[n]
            flexible = next((g for g in f.groups if not g.rigid), None)
            ids = f.baskets if flexible is None else [i for seg in flexible.segments[lo:hi] for i in seg]
            out += [book.baskets[i] for i in ids]
        return out

    def chains(self, start: list[Taken], effort: Effort, cycle: int = 0, focus: list[str] = ()) -> list[tuple]:
        """For each chain: welfare, MWh of each unit in `focus`, and the families taken."""
        threads = effort.threads or min(effort.chains, os.cpu_count() or 1)
        return self.core.search(start, effort.seed * 1000 + cycle, effort.tries, effort.chains, threads, effort.heat,
                                [self.units[u] for u in focus], self.hours)

    def solve(self, req: Request, start: list[Taken], effort: Effort, relaxation, focus: list[str] = ()):
        """The accepted baskets as a book of their own, their shares, the families taken, and for each chain
        of the last cycle what the units in `focus` sold together (MWh). `relaxation()` gives that of
        the auction; it can be computed while the chains run."""
        mine = {n for n, (_, f) in enumerate(self.families) if f.unit in focus and n not in self.gone}
        book = vol = None
        for cycle in range(effort.cycles):
            ends = self.chains(start, effort, cycle, focus)
            best = max(ends, key=lambda e: e[0])[2]
            free = mine | relaxation().undecided(self, best, effort.extra)
            book, vol = finish(req, self, best, [e[2] for e in ends], free, effort.seconds)
            start = self.taken(vol.sell)
        return book, vol, start, [sum(e[1]) for e in ends]


class Relaxation:
    """The auction without its yes/no conditions. Its welfare is a bound: no solution is worth more. It also
    says how much of each family it would take, and what forcing the family the other way would cost."""

    def __init__(self, book: Book):
        self.model = VolumeModel(book)
        self.on = {b.id: {self.model.on[i], self.model.whole[i]} for i, b in enumerate(book.baskets)}
        self.units = {b.id: b.unit for b in book.baskets}
        self.h = self.model._highs(0)
        self._run()

    def _run(self) -> None:
        self.h.setOptionValue("solve_relaxation", True)
        self.h.run()
        s = self.h.getSolution()
        self.share, self.cost = np.array(s.col_value), np.abs(np.array(s.col_dual))
        self.bound = float(self.h.getInfo().objective_function_value)

    def edit(self, book: Book, remove: set[str] = frozenset()) -> "Relaxation":
        """The same without the units in `remove` and with the offers in `book`. Goes on from the known
        solution, which takes a fraction of the time."""
        small = VolumeModel(book)
        count, first = len(small.cost) - len(small.buy), len(self.model.cost)  # its last columns are NESO's bids
        # The balances are the last rows of both models, one for each product and window with any volume.
        keys = [k for k, terms in self.model.balance.items() if terms]
        row_of = {k: len(self.model.rows) - len(keys) + n for n, k in enumerate(keys)}
        balances = [(k, terms) for k, terms in small.balance.items() if terms]
        entries: list[list[tuple[int, float]]] = [[] for _ in range(count)]
        for k, terms in balances:
            for c, mw in terms.items():
                if c < count:
                    if k not in row_of:
                        raise Unsupported(f"NESO bids for no {k[0]} at {k[1]}")
                    entries[c].append((row_of[k], mw))
        new = object.__new__(Relaxation)
        new.model = self.model
        new.on = {**self.on, **{b.id: {first + small.on[i], first + small.whole[i]} for i, b in enumerate(book.baskets)}}
        new.units = {**self.units, **{b.id: b.unit for b in book.baskets}}
        h = new.h = highspy.Highs()
        h.setOptionValue("output_flag", False)
        h.passModel(self.h.getLp())
        h.setBasis(self.h.getBasis())
        gone = np.array(sorted({c for b, cols in self.on.items() if self.units[b] in remove for c in cols}), dtype=np.int32)
        if len(gone):
            h.changeColsBounds(len(gone), gone, np.zeros(len(gone)), np.zeros(len(gone)))
        h.addCols(count, np.array(small.cost[:count]), np.zeros(count), np.array(small.upper[:count]),
                  sum(map(len, entries)), np.cumsum([0] + [len(e) for e in entries[:-1]], dtype=np.int32),
                  np.array([r for e in entries for r, _ in e], dtype=np.int32),
                  np.array([v for e in entries for _, v in e], dtype=float))
        rows = small.rows[:len(small.rows) - len(balances)]
        if rows:
            h.addRows(len(rows), np.array([r[0] for r in rows], dtype=float), np.array([r[1] for r in rows], dtype=float),
                      sum(len(r[2]) for r in rows), np.cumsum([0] + [len(r[2]) for r in rows[:-1]], dtype=np.int32),
                      np.array([first + c for r in rows for c in r[2]], dtype=np.int32),
                      np.array([v for r in rows for v in r[2].values()], dtype=float))
        new._run()
        return new

    def undecided(self, search: "Search", taken: list[Taken], most: int) -> set[int]:
        """First the families where a solution and the relaxation disagree, then those that cost least to change."""
        on = {b.id for b in search.baskets(taken)}
        share, cost, rank = self.share.tolist(), self.cost.tolist(), []
        for n, (book, f) in enumerate(search.families):
            least = np.inf
            for i in f.baskets if n not in search.gone else ():
                b = book.baskets[i].id
                for c in self.on.get(b, ()):
                    least = min(least, -1.0 if abs(share[c] - (b in on)) > 1e-6 else cost[c])
            if least < np.inf:
                rank.append((least, n))
        rank.sort()
        return {n for _, n in rank[:most]}


def finish(req: Request, search: Search, taken: list[Taken], others: list[list[Taken]] = (), free: set[int] = frozenset(),
           seconds: float = 0.0) -> tuple[Book, Volumes]:
    """The exact last step. Alone, `taken` leaves only shares to decide: a linear program. With `others`,
    the best combination of all these solutions: families they agree on are held, those they disagree
    on and those in `free` are open, and the rest is out."""
    sets = [set(taken), *map(set, others)]
    agreed = set.intersection(*sets)
    open_ = {t[0] for t in set.union(*sets) - agreed} | set(free)
    held = [t for t in agreed if t[0] not in open_]
    fixed = search.baskets(held)
    baskets = fixed + [search.families[n][0].baskets[i] for n in sorted(open_) for i in search.families[n][1].baskets]
    book = Book(req.model_copy(update={"baskets": baskets}))
    model = VolumeModel(book)
    model._int = np.array(model.integer, dtype=bool)
    h = model._highs(0)
    index = np.flatnonzero(model._int).astype(np.int32)

    def switched_on(ids: set[str]) -> np.ndarray:
        on = np.zeros(len(model.cost))
        for i, b in enumerate(book.baskets):
            if b.id in ids:
                on[model.on[i]] = on[model.whole[i]] = 1.0
        return on[index]

    start = switched_on({b.id for b in search.baskets(taken)})
    h.changeColsBounds(len(index), index, start, start)
    h.setOptionValue("solve_relaxation", True)
    x, _, _ = model._run(h, None, 60.0, 0.0)
    if x is None:
        raise RuntimeError("the search returned baskets that do not fit together")
    if open_:
        h.setOptionValue("solve_relaxation", False)
        h.changeColsBounds(len(index), index, switched_on({b.id for b in fixed}), np.array(model.upper)[index])
        y, _, _ = model._run(h, x, seconds, 0.0)
        x = x if y is None else y
    return book, model.read(x, float("nan"), "time_limit")


def clear(request: Request | dict, effort: Effort | None = None) -> Response:
    """The heuristic counterpart of `engine.clear`: a rounded relaxation, and then the search."""
    t0 = time.perf_counter()
    req = request if isinstance(request, Request) else Request.model_validate(request)
    book = Book(req)
    search = Search(book)
    model = VolumeModel(book)
    model._int = np.array(model.integer)
    h = model._highs(0)
    x = model._round_relaxation(h, ROUNDING)
    start = search.taken(model.read(x, float("nan"), "time_limit").sell)
    relaxation = Relaxation(book)
    _, vol, _, _ = search.solve(req, start, effort or Effort(), lambda: relaxation)
    vol.bound = relaxation.bound
    prices = solve_prices(book, vol.sell, vol.buy)
    return respond(book, vol, prices, list(req.notes) + price_notes(prices), 0, time.perf_counter() - t0)


def price_notes(prices: Prices) -> list[str]:
    if not prices.conflicts:
        return []
    return ["prices above the limit of buy orders that may not lose money: "
            + ", ".join(b for b, _ in prices.conflicts) + "; clear this auction with the exact method"]
