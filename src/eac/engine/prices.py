"""Step 2: one price per product and window. A linear program that minimises procurement cost
while no accepted seller loses money."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import highspy

from .book import Book, Key

TOL = 1e-7
DUAL_TOL = 1e-5


@dataclass
class Prices:
    price: dict[Key, float]
    conflicts: list[tuple[str, set[int]]]  # buy orders whose limit had to be broken, and the baskets that forced it


def solve_prices(book: Book, sell: dict[str, float], buy: dict[str, float], volumes: dict[Key, float] | None = None,
                 slack_cost: float = 1e4) -> Prices:
    h = highspy.Highs()
    h.setOptionValue("output_flag", False)
    lo, hi = [0.0] * book.n_prices, [0.0] * book.n_prices
    for k, n in book.price_index.items():
        lo[n], hi[n] = book.limit(k[0])

    volume = [0.0] * book.n_prices
    rows: list[tuple[float, dict[int, float], set[int]]] = []

    def no_loss(parts: list[tuple[float, dict[int, float]]], who: set[int]) -> None:
        """Over these windows together, the prices must cover what was asked."""
        asked, terms = sum(a for a, _ in parts), defaultdict(float)
        for _, t in parts:
            for p, q in t.items():
                terms[p] += q
        if len(terms) == 1:  # a plain price floor
            (p, q), = terms.items()
            rows.append((asked / q, {p: 1.0}, who))
        elif terms:
            rows.append((asked, terms, who))

    for f in book.families:
        who = set(f.baskets)
        run_of = {i: g for g in f.groups for i in g.baskets}
        parts: dict[int, tuple[float, dict[int, float]]] = {}         # basket -> asked, MWh by price
        child: dict[tuple[int, int], tuple[float, dict[int, float]]] = {}
        for i in f.baskets:
            b = book.baskets[i]
            asked_b, terms_b = 0.0, defaultdict(float)
            for n, o in enumerate(b.orders):
                r = sell.get(o.id, 0.0)
                if r <= TOL:
                    continue
                asked, terms = 0.0, defaultdict(float)
                for leg in o.legs:
                    q = r * leg.mw * b.hours
                    if q:
                        p = book.price_index[leg.product, b.start]
                        volume[p] += q
                        terms[p] += q
                        terms_b[p] += q
                        asked += q * leg.price
                asked_b += asked
                if o.type != "PARENT" and terms:
                    child[i, n] = (asked, terms)
            if terms_b:
                parts[i] = (asked_b, terms_b)
        if not parts:
            continue
        for (i, n), c in child.items():
            if i not in run_of:
                no_loss([c], who)
        for g in f.groups:
            for n in sorted({n for i, n in child if i in g.baskets}):  # a child is judged over the whole run
                no_loss([child[i, n] for i in g.baskets if (i, n) in child], who)
            # Not in NESO's documents, but its prices never break it (docs/replication.md): a run must not
            # gain by dropping windows at either end, as long as what is left is long enough.
            run = [[i for i in seg if i in parts] for seg in g.segments]
            run = [seg for seg in run if seg]
            length = sum(map(len, run))
            for pieces in (run, run[::-1]):
                cut: list[int] = []
                for seg in pieces[:-1]:
                    cut = cut + seg
                    if length - len(cut) < g.min_windows:
                        break
                    no_loss([parts[i] for i in cut], who)
        no_loss(list(parts.values()), who)

    if volumes is not None:
        volume = [0.0] * book.n_prices
        for k, mw in volumes.items():
            volume[book.price_index[k]] += mw * book.hours[k]
    volume = [round(v, 2) for v in volume]  # solver noise must not break ties between equal volumes
    # A buy order that may not lose money caps the price it pays.
    caps: list[tuple[int, float, str]] = []
    for b in book.buys:
        if not b.paradoxical_acceptance and buy.get(b.id, 0.0) > TOL and b.mw > 0:
            p = book.price_index[b.product, b.start]
            if b.price < hi[p]:
                caps.append((p, max(b.price, lo[p]), b.id))

    # Windows where nothing clears price at zero, or as near as the limits allow.
    for p in range(book.n_prices):
        h.addVar(lo[p] if volume[p] > 0 else max(lo[p], 0.0), hi[p])
        h.changeColCost(p, volume[p] if volume[p] > 0 else 1e-3)
    for asked, terms, _ in rows:
        scale = max(terms.values())
        h.addRow(asked / scale, highspy.kHighsInf, len(terms), list(terms), [q / scale for q in terms.values()])
    n = book.n_prices
    for p, cap, _ in caps:
        h.addVar(0.0, highspy.kHighsInf)
        h.changeColCost(n, slack_cost * (volume[p] + 1.0))
        h.addRow(-highspy.kHighsInf, cap, 2, [p, n], [1.0, -1.0])
        n += 1
    h.run()
    if h.getModelStatus() != highspy.HighsModelStatus.kOptimal:
        raise RuntimeError(f"no prices found: {h.modelStatusToString(h.getModelStatus())}")
    sol = h.getSolution()
    x, dual = list(sol.col_value), list(sol.row_dual)
    x[:book.n_prices] = _smoothest(h, book.n_prices)
    price = {k: x[n] for k, n in book.price_index.items()}

    broken = [(m, c) for m, c in enumerate(caps) if x[book.n_prices + m] > 0.005]
    conflicts = []
    if broken:
        # Rows that push prices up, connected to the broken cap through shared products.
        tight = [(set(t), who) for (_, t, who), d in zip(rows, dual) if abs(d) > TOL]
        for _, (p, _, buy_id) in broken:
            reach, who, grew = {p}, set(), True
            while grew:
                grew = False
                for terms, baskets in tight:
                    if terms & reach and not baskets <= who:
                        reach |= terms
                        who |= baskets
                        grew = True
            conflicts.append((buy_id, who))
    return Prices(price, conflicts)


def _smoothest(h: highspy.Highs, n: int) -> list[float]:
    """Among the price sets that cost the same, NESO publishes the one with the least sum of squares.
    Not in its documents; found by comparison with its prices (docs/replication.md)."""
    total, rows = h.getNumCol(), h.getNumRow()
    sol, lp = h.getSolution(), h.getLp()
    x, act = list(sol.col_value), list(sol.row_value)
    col_dual, row_dual = list(sol.col_dual), list(sol.row_dual)
    lower, upper = list(lp.row_lower_), list(lp.row_upper_)
    # The sets of equal cost are those that keep every row and bound with a shadow price tight.
    for p in range(total):
        h.changeColCost(p, 0.0)
        if p >= n or abs(col_dual[p]) > DUAL_TOL:
            h.changeColBounds(p, x[p], x[p])
    for r in range(rows):
        if abs(row_dual[r]) > DUAL_TOL:
            at = lower[r] if abs(act[r] - lower[r]) <= abs(act[r] - upper[r]) else upper[r]
            h.changeRowBounds(r, at, at)
    q = highspy.HighsHessian()
    q.dim_, q.format_ = total, highspy.HessianFormat.kTriangular
    q.start_ = list(range(n + 1)) + [n] * (total - n)
    q.index_, q.value_ = list(range(n)), [2.0] * n
    h.passHessian(q)
    h.setOptionValue("time_limit", 60.0)
    h.run()
    if h.getModelStatus() != highspy.HighsModelStatus.kOptimal:
        return x[:n]
    return list(h.getSolution().col_value[:n])
