"""Step 1: which orders to accept. A mixed-integer program that maximises welfare."""
from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime

import highspy
import numpy as np

from .book import Book
from .schema import SLOT

INF = highspy.kHighsInf
FIRST_SHARE = 0.3  # part of the time limit spent on the whole problem at once


def status_of(value: float, bound: float, gap: float, finished: bool) -> str:
    """`optimal` only when it is proven, `gap` when the search ended because the requested gap was reached."""
    miss = bound - value
    if miss <= max(1e-4, 1e-9 * abs(value)) or (finished and gap == 0):
        return "optimal"
    if finished or miss <= gap * abs(value):
        return "gap"
    return "time_limit"


@dataclass
class Volumes:
    """Accepted shares, by order id."""

    sell: dict[str, float]
    buy: dict[str, float]
    welfare: float
    bound: float
    status: str
    x: np.ndarray | None = None


@dataclass
class VolumeModel:
    book: Book
    cost: list[float] = field(default_factory=list)
    upper: list[float] = field(default_factory=list)
    integer: list[bool] = field(default_factory=list)
    rows: list[tuple[float, float, dict[int, float]]] = field(default_factory=list)
    on: dict[int, int] = field(default_factory=dict)        # basket -> column that switches it on
    whole: dict[int, int] = field(default_factory=dict)     # basket -> column of its family
    share: dict[tuple[int, int], int] = field(default_factory=dict)  # basket, order -> column
    buy: list[int] = field(default_factory=list)

    def col(self, cost: float, integer: bool, upper: float = 1.0) -> int:
        self.cost.append(cost)
        self.upper.append(upper)
        self.integer.append(integer)
        return len(self.cost) - 1

    def row(self, lo: float, hi: float, terms: dict[int, float]) -> None:
        self.rows.append((lo, hi, terms))

    def __post_init__(self):
        book = self.book
        self.balance: dict = {k: defaultdict(float) for k in book.keys}
        for f in book.families:
            self._family(f)
        self._overlaps()
        self._buys()
        for terms in self.balance.values():
            if terms:
                self.row(0.0, 0.0, dict(terms))

    # -- sell side -------------------------------------------------------------------------------

    def _supply(self, col: int, i: int, o) -> None:
        b = self.book.baskets[i]
        self.cost[col] -= self.book.cost(b, o)
        for leg in o.legs:
            if leg.mw:
                self.balance[leg.product, b.start][col] += leg.mw

    def _family(self, f) -> None:
        whole = self.col(0.0, True)
        self.whole.update(dict.fromkeys(f.baskets, whole))
        in_group = {i for g in f.groups for i in g.baskets}
        for i in f.baskets:
            if i not in in_group:
                self._block([i], whole)
        for g in f.groups:
            if g.rigid:
                if self.book.blocked & set(g.baskets):
                    self.upper[whole] = 0.0
                self._block(g.baskets, whole)
            else:
                self._flexible(g, whole)

    def _block(self, ids: list[int], on: int) -> None:
        """Baskets taken together, whose matching orders share one ratio."""
        book = self.book
        for i in ids:
            self.on[i] = on
        bs = [book.baskets[i] for i in ids]
        subs: dict[int, float] = {}
        for n, o0 in enumerate(bs[0].orders):
            orders = [b.orders[n] for b in bs]
            if o0.type == "PARENT":
                for i, o in zip(ids, orders):
                    self._supply(on, i, o)
                    self.share[i, n] = on
                continue
            # An order asking more than NESO's best bids can never add welfare: buys are divisible.
            if sum(book.cost(b, o) for b, o in zip(bs, orders)) > sum(book.worth(b, o) for b, o in zip(bs, orders)):
                continue
            y = self.col(0.0, False)
            for i, o in zip(ids, orders):
                self._supply(y, i, o)
                self.share[i, n] = y
            if o0.type == "CHILD":
                self.row(-INF, 0.0, {y: 1.0, on: -1.0})
            else:
                subs[y] = 1.0
        if subs:
            self.row(-INF, 0.0, {**subs, on: -1.0})

    def _flexible(self, g, whole: int) -> None:
        """One run of consecutive windows, at least `min_windows` long, with the same MW in each."""
        book = self.book
        seg_on = []
        for seg in g.segments:
            x = self.col(0.0, True, 0.0 if book.blocked & set(seg) else 1.0)
            seg_on.append(x)
            for i in seg:
                self.on[i] = x
                for n, o in enumerate(book.baskets[i].orders):
                    if o.type == "PARENT":
                        self._supply(x, i, o)
                        self.share[i, n] = x
            self.row(-INF, 0.0, {x: 1.0, whole: -1.0})
        starts = []
        for k, x in enumerate(seg_on):
            u = self.col(0.0, False)
            starts.append(u)
            self.row(-INF, 0.0, {x: 1.0, u: -1.0, **({seg_on[k - 1]: -1.0} if k else {})})
        self.row(-INF, 0.0, {**{u: 1.0 for u in starts}, whole: -1.0})
        self.row(0.0, INF, {**{x: float(len(s)) for x, s in zip(seg_on, g.segments)}, whole: -float(g.min_windows)})

        first = book.baskets[g.baskets[0]]
        subs: list[dict[int, float]] = [{} for _ in g.segments]
        for n, o0 in enumerate(first.orders):
            if o0.type == "PARENT":
                continue
            if all(book.cost(b := book.baskets[i], b.orders[n]) > book.worth(b, b.orders[n]) for i in g.baskets):
                continue
            ratio = self.col(0.0, False)
            for s, (seg, x) in enumerate(zip(g.segments, seg_on)):
                y = self.col(0.0, False)
                for i in seg:
                    self._supply(y, i, book.baskets[i].orders[n])
                    self.share[i, n] = y
                self.row(-INF, 0.0, {y: 1.0, ratio: -1.0})
                self.row(-1.0, INF, {y: 1.0, ratio: -1.0, x: -1.0})
                if o0.type == "CHILD":
                    self.row(-INF, 0.0, {y: 1.0, x: -1.0})
                else:
                    subs[s][y] = 1.0
        for terms, x in zip(subs, seg_on):
            if terms:
                self.row(-INF, 0.0, {**terms, x: -1.0})

    def _overlaps(self) -> None:
        """A unit delivers one basket at a time."""
        at: dict[tuple, set[int]] = defaultdict(set)
        for i, b in enumerate(self.book.baskets):
            for t in self.book.slots(b):
                at[b.unit, t].add(self.on[i])
        for cols in {frozenset(c) for c in at.values() if len(c) > 1}:
            self.row(-INF, 1.0, dict.fromkeys(cols, 1.0))

    # -- buy side --------------------------------------------------------------------------------

    def _buys(self) -> None:
        joined: dict[str, int] = {}
        families: dict[str, dict[int, float]] = defaultdict(dict)
        for b in self.book.buys:
            if b.joined_family is not None and b.joined_family in joined:
                z = joined[b.joined_family]
            else:
                z = self.col(0.0, False)
                if b.joined_family is not None:
                    joined[b.joined_family] = z
            self.buy.append(z)
            self.cost[z] += b.mw * b.price * b.hours
            if b.mw:
                self.balance[b.product, b.start][z] -= b.mw
            if b.substitutability_family is not None:
                families[b.substitutability_family][z] = 1.0
        for terms in families.values():
            self.row(-INF, 1.0, terms)

    def forbid(self, buy_id: str, baskets: set[int], sell: dict[str, float]) -> None:
        """Rule out paying this buy order's price together with these accepted baskets."""
        on = {self.on[i] for i in baskets if any(
            o.type == "PARENT" and sell.get(o.id, 0) > 0.5 for o in self.book.baskets[i].orders)}
        n = next(k for k, b in enumerate(self.book.buys) if b.id == buy_id)
        taken = self.col(0.0, True)
        self.row(-INF, 0.0, {self.buy[n]: 1.0, taken: -1.0})
        self.row(-INF, float(len(on)), {**dict.fromkeys(on, 1.0), taken: 1.0})

    # -- solve -----------------------------------------------------------------------------------

    def _highs(self, threads: int) -> highspy.Highs:
        n = len(self.cost)
        lp = highspy.HighsLp()
        lp.num_col_, lp.num_row_ = n, len(self.rows)
        lp.sense_ = highspy.ObjSense.kMaximize
        lp.col_cost_ = np.array(self.cost)
        lp.col_lower_, lp.col_upper_ = np.zeros(n), np.array(self.upper)
        lp.row_lower_ = np.array([r[0] for r in self.rows], dtype=float)
        lp.row_upper_ = np.array([r[1] for r in self.rows], dtype=float)
        lp.a_matrix_.format_ = highspy.MatrixFormat.kRowwise
        lp.a_matrix_.start_ = np.cumsum([0] + [len(r[2]) for r in self.rows])
        lp.a_matrix_.index_ = np.array([c for r in self.rows for c in r[2]], dtype=np.int32)
        lp.a_matrix_.value_ = np.array([v for r in self.rows for v in r[2].values()], dtype=float)
        kinds = (highspy.HighsVarType.kContinuous, highspy.HighsVarType.kInteger)
        lp.integrality_ = [kinds[i] for i in self.integer]
        h = highspy.Highs()
        h.setOptionValue("output_flag", False)
        h.setOptionValue("mip_abs_gap", 1e-4)
        h.setOptionValue("threads", int(threads))
        h.passModel(lp)
        return h

    def _run(self, h: highspy.Highs, start: np.ndarray | None, seconds: float, gap: float):
        """One solver call. Returns the solution (or None), the bound, and whether it was finished."""
        h.setOptionValue("time_limit", max(0.1, float(seconds)))
        h.setOptionValue("mip_rel_gap", float(gap))
        if start is not None:
            sol = highspy.HighsSolution()
            sol.col_value = list(np.pad(start, (0, len(self.cost) - len(start))))
            h.setSolution(sol)
        h.run()
        info, status = h.getInfo(), h.getModelStatus()
        if info.primal_solution_status != 2:
            return None, info.mip_dual_bound, False
        x = np.array(h.getSolution().col_value)
        x[self._int] = np.round(x[self._int])
        x[np.abs(x) < 1e-9] = 0.0
        return x, info.mip_dual_bound, status == highspy.HighsModelStatus.kOptimal

    def solve(self, time_limit: float, gap: float, threads: int, start: dict[str, float] | None = None) -> Volumes:
        """Three stages: round the relaxation into a good first solution; try the whole problem, which
        settles small auctions and gives the bound; spend what is left re-solving one stretch of the day
        at a time with the rest held, which improves large auctions much faster than branching does.

        `start` (order id -> accepted share) replaces the first stage: the result then only leaves that
        solution for a better one."""
        t0 = time.perf_counter()
        self._int = np.array(self.integer)
        h = self._highs(threads)
        first = self._round_relaxation(h, 0.15 * time_limit) if start is None else self._from_shares(h, start)
        x, bound, done = self._run(h, first, max(time_limit * FIRST_SHARE, 1.0), gap)
        if x is None:
            raise RuntimeError("no solution found within the time limit")
        if not done:
            x = self._improve(h, x, bound, gap, t0 + time_limit)
        value = float(np.dot(self.cost, x))
        return self.read(x, bound, status_of(value, bound, gap, done))

    def _from_shares(self, h: highspy.Highs, shares: dict[str, float]) -> np.ndarray:
        """The best solution with the same baskets switched on."""
        value = np.zeros(len(self.cost))
        for i, b in enumerate(self.book.baskets):
            if any(o.type == "PARENT" and shares.get(o.id, 0.0) > 0.5 for o in b.orders):
                value[self.on[i]] = value[self.whole[i]] = 1.0
        index = np.flatnonzero(self._int).astype(np.int32)
        h.changeColsBounds(len(index), index, value[index], value[index])
        x, _, _ = self._run(h, None, 60.0, 0.0)
        h.changeColsBounds(len(index), index, np.zeros(len(index)), np.array(self.upper)[index])
        return np.zeros(len(self.cost)) if x is None else x

    def _round_relaxation(self, h: highspy.Highs, seconds: float) -> np.ndarray:
        """Hold every yes/no choice the relaxation already settles, and solve for the others."""
        index = np.flatnonzero(self._int).astype(np.int32)
        upper = np.array(self.upper)[index]
        h.setOptionValue("solve_relaxation", True)
        h.run()
        h.setOptionValue("solve_relaxation", False)
        relaxed = np.array(h.getSolution().col_value)[index]
        no, yes = relaxed < 1e-6, relaxed > 1 - 1e-6
        h.changeColsBounds(len(index), index, np.where(yes, 1.0, 0.0), np.where(no, 0.0, upper))
        nothing = np.zeros(len(self.cost))
        x, _, _ = self._run(h, None, seconds, 0.0)
        h.changeColsBounds(len(index), index, np.zeros(len(index)), upper)
        return nothing if x is None else x

    def _improve(self, h: highspy.Highs, x: np.ndarray, bound: float, gap: float, deadline: float) -> np.ndarray:
        index = np.flatnonzero(self._int).astype(np.int32)
        upper = np.array(self.upper)[index]
        spans: dict[int, list[datetime]] = defaultdict(list)
        for i, b in enumerate(self.book.baskets):
            spans[self.on[i]] += [b.start, b.end - SLOT]
        day = min(b.start for b in self.book.buys)
        begin = np.full(len(self.cost), -1e9)  # columns without a window are always free
        finish = np.full(len(self.cost), 1e9)
        for c, ts in spans.items():
            begin[c] = (min(ts) - day).total_seconds() / 3600
            finish[c] = (max(ts) - day).total_seconds() / 3600
        begin, finish = begin[index], finish[index]
        value = float(np.dot(self.cost, x))
        length = (max(b.end for b in self.book.buys) - day).total_seconds() / 3600
        for width in (4.0, 8.0, 12.0, 16.0):
            stale, k = 0, 0
            steps = max(1, int(np.ceil((length - width) / 4.0)) + 1)
            while stale < steps:
                left = deadline - time.perf_counter()
                if left < 1.0 or bound - value <= max(1e-4, gap * abs(value)):
                    return x
                lo = 4.0 * (k % steps)
                k += 1
                free = (begin < lo + width) & (finish >= lo)
                now = x[index]
                h.changeColsBounds(len(index), index, np.where(free, 0.0, now), np.where(free, upper, now))
                y, _, _ = self._run(h, x, min(left, 2.5 * width), 0.0)
                new = float(np.dot(self.cost, y)) if y is not None else -np.inf
                if new > value + 1e-3:
                    x, value, stale = y, new, 0
                else:
                    stale += 1
        return x

    def read(self, x: np.ndarray, bound: float, status: str) -> Volumes:
        sell = {self.book.baskets[i].orders[n].id: float(x[c]) for (i, n), c in self.share.items() if x[c] > 0}
        buy = {b.id: float(x[c]) for b, c in zip(self.book.buys, self.buy) if x[c] > 0}
        return Volumes(sell, buy, float(np.dot(self.cost, x)), float(bound), status, x)
