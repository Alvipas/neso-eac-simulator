"""One change to an auction whose solution is known. Most yes/no choices are held at the known solution;
the solver decides again only those that cost little to change. See docs/single-offer.md."""
from __future__ import annotations

import time
from collections import defaultdict

import numpy as np

from .book import Book
from .volumes import VolumeModel, Volumes

TIE = 0.002    # GBP per MWh for keeping what the known solution chose: breaks ties, and nothing else
FIRST, MORE = 400, 1000   # yes/no choices left free in the first solve, and in the later ones
WINDOW = 8.0   # hours: the later solves look at one stretch of the day at a time


class LocalModel:
    """`added` baskets are not in the known solution, and `removed` ones leave the auction.
    `improve(x, changed=False)` works on the auction as it was, `changed=True` on the new one."""

    def __init__(self, book: Book, known: dict[str, float], added: set[int], removed: set[int] = frozenset(),
                 threads: int = 0):
        self.book, self.added, self.removed = book, set(added), set(removed)
        self.model = m = VolumeModel(book)
        m._int = np.array(m.integer)
        self.cost = np.array(m.cost)
        self.index = np.flatnonzero(m._int).astype(np.int32)
        self.at = {int(c): n for n, c in enumerate(self.index)}
        self.upper = np.array(m.upper)[self.index]
        self.own, self.gone = self._switches(self.added), self._switches(self.removed)
        self.relaxation = m._highs(threads)   # its own solver: it must not see the other's solutions
        self.relaxation.setOptionValue("solve_relaxation", True)
        self.bound = float("inf")
        self._keep_ties(known)
        self.h = m._highs(threads)
        self._windows()
        self.repaired: set[int] = set()   # baskets whose known choice breaks a rule
        self.known = self._known(known)

    # -- the known solution ----------------------------------------------------------------------

    def _switches(self, baskets) -> np.ndarray:
        out = np.zeros(len(self.index), bool)
        for i in baskets:
            out[self.at[self.model.on[i]]] = out[self.at[self.model.whole[i]]] = True
        return out

    def _windows(self) -> None:
        self.day = min(b.start for b in self.book.buys)
        hour = lambda t: (t - self.day).total_seconds() / 3600
        self.length = hour(max(b.end for b in self.book.buys))
        self.begin, self.end = np.full(len(self.index), np.inf), np.full(len(self.index), -np.inf)
        for i, b in enumerate(self.book.baskets):
            for c in {self.model.on[i], self.model.whole[i]}:
                n = self.at[c]
                self.begin[n], self.end[n] = min(self.begin[n], hour(b.start)), max(self.end[n], hour(b.end))

    def _keep_ties(self, known: dict[str, float]) -> None:
        mwh: dict[int, float] = defaultdict(float)
        state: dict[int, list[float]] = defaultdict(list)
        for (i, n), c in self.model.share.items():
            if i not in self.added:
                b = self.book.baskets[i]
                mwh[c] += b.hours * sum(leg.mw for leg in b.orders[n].legs)
                state[c].append(known.get(b.orders[n].id, 0.0))
        for c, q in mwh.items():
            r = sum(state[c]) / len(state[c])
            self.model.cost[c] += TIE * max(q, 0.5) * (1 if r > 0.999 else -1 if r < 1e-5 else 0)

    def _known(self, known: dict[str, float]) -> np.ndarray:
        """The best solution with the known yes/no choices. Those that break a rule (NESO's files have
        gaps) are left to the solver."""
        m, on = self.model, np.zeros(len(self.model.cost))
        for i, b in enumerate(self.book.baskets):
            if any(o.type == "PARENT" and known.get(o.id, 0.0) > 0.5 for o in b.orders):
                on[m.on[i]] = on[m.whole[i]] = 1.0
        free = on[self.index] > self.upper
        for lo, hi, terms in m.rows:
            if all(m._int[c] for c in terms):
                total = sum(v * on[c] for c, v in terms.items())
                if not lo - 1e-9 <= total <= hi + 1e-9:
                    free[[self.at[c] for c in terms]] = True
        self.repaired = {i for i, c in m.on.items() if free[self.at[c]] or free[self.at[m.whole[i]]]}
        free = (free | self._switches(self.repaired)) & ~self.own
        now = np.minimum(on[self.index], self.upper)
        x, _ = self._run(np.where(free, 0.0, now), np.where(free, self.upper, now), None, 30.0)
        if x is None:
            raise RuntimeError("the known solution breaks this auction's rules in too many places: clear it in full")
        return x

    def without(self, x: np.ndarray, out: np.ndarray) -> np.ndarray:
        """The same yes/no choices with some switched off."""
        now = np.where(out, 0.0, np.round(x[self.index]))
        y, _ = self._run(now, now, None, 30.0)
        if y is None:
            raise RuntimeError("no solution without these offers: clear the auction in full")
        return y

    def restored(self, x: np.ndarray, before: np.ndarray) -> np.ndarray | None:
        """The auction as it was, with the yes/no choices that `x` made for the others."""
        now = np.where(self.own, 0.0, np.where(self.gone, np.round(before[self.index]), np.round(x[self.index])))
        return self._run(now, now, None, 30.0)[0]

    # -- solve -----------------------------------------------------------------------------------

    def _run(self, lo, hi, start, seconds: float):
        self.h.changeColsBounds(len(self.index), self.index, lo, hi)
        x, _, done = self.model._run(self.h, start, seconds, 0.0)
        return x, done

    def _relax(self, shut: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Without the yes/no conditions the auction solves in under a second. That gives the share of
        each choice, and what it would cost at least to force it the other way."""
        h, n = self.relaxation, len(self.index)
        h.changeColsBounds(n, self.index, np.zeros(n), np.where(shut, 0.0, self.upper))
        h.run()
        s = h.getSolution()
        self.bound = h.getInfo().objective_function_value
        return np.array(s.col_value)[self.index], np.abs(np.array(s.col_dual)[self.index])

    def _value(self, x: np.ndarray) -> float:
        return float(np.dot(self.model.cost, x))

    def welfare(self, x: np.ndarray) -> float:
        return float(np.dot(self.cost, x))

    def improve(self, x: np.ndarray, changed: bool, seconds: float) -> list[np.ndarray]:
        """Better and better solutions, starting from `x`; the last is the best. Always free: the offer.
        Then the choices that cost least to change, first over the whole day and then by stretches of it."""
        end = time.perf_counter() + seconds
        shut = self.gone if changed else self.own
        share, price = self._relax(shut)
        mine = (self.own | self.gone) & ~shut
        steps = [x]

        def run(count: int, cap: float, lo: float = -np.inf, hi: float = np.inf) -> None:
            best = steps[-1]
            now = np.round(best[self.index])
            rank = np.where(np.abs(share - now) > 1e-6, -1.0, price)  # first, those the relaxation disagrees with
            rank[(self.begin >= hi) | (self.end <= lo)] = np.inf
            pick = np.argsort(rank, kind="stable")[:count]
            free = mine.copy()
            free[pick[rank[pick] < np.inf]] = True
            low, high = np.where(free, 0.0, now), np.where(free, self.upper, now)
            low[shut] = high[shut] = 0.0
            y, _ = self._run(low, high, best, min(cap, max(0.5, end - time.perf_counter())))
            steps.append(y if y is not None and self._value(y) > self._value(best) + 1e-6 else best)

        run(FIRST, 0.2 * seconds)
        run(MORE, 0.5 * seconds)   # shorter, it misses swaps of one all-day block for another
        for lo, hi in self._stretches(mine):
            if end - time.perf_counter() < 1.0:
                break
            run(MORE, 0.15 * seconds, lo, hi)
        return steps

    def _stretches(self, mine) -> list[tuple[float, float]]:
        lo, hi = (self.begin[mine].min(), self.end[mine].max()) if mine.any() else (0.0, self.length)
        starts = np.arange(0.0, max(self.length - WINDOW, 0.0) + 0.1, WINDOW / 2)
        return [(s, s + WINDOW) for s in starts if s < hi and s + WINDOW > lo]

    def read(self, x: np.ndarray) -> Volumes:
        v = self.model.read(x, self.bound, "time_limit")
        v.welfare = self.welfare(x)
        return v
