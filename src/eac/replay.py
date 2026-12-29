"""Compare the engine with what NESO published. Four checks, each isolating one part:

1. rules    NESO's result breaks none of our rules
2. prices   our price step, given NESO's volumes, gives NESO's prices
3. welfare  our own volumes are worth at least as much as NESO's
4. clearing prices and orders of a full run from the raw offers, against NESO's
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from .data.convert import Published
from .engine.book import Book
from .engine.prices import solve_prices
from .engine.result import reasons, round_price
from .engine.schema import Request, Response

PENNY = 0.0101
FMT = "%Y-%m-%dT%H:%M:%S"


def stamp(k) -> tuple[str, str]:
    return k[0], k[1].strftime(FMT)


def published_welfare(book: Book, pub: Published) -> float:
    bought = sum(pub.buy_mw[b.id] * b.price * b.hours for b in book.buys)
    asked = sum(b.hours * sum(pub.sell_mw[o.id][leg.product] * leg.price for leg in o.legs)
                for b in book.baskets for o in b.orders)
    return bought - asked


def check_rules(book: Book, pub: Published) -> list[str]:
    """Every way in which NESO's result breaks the rules as we understand them."""
    bad: list[str] = []
    price = {k: pub.price[stamp(k)] for k in book.keys}
    sold: dict = defaultdict(float)
    busy: dict = defaultdict(set)
    for f in book.families:
        states = set()
        pooled = mwh = 0.0
        child: dict = defaultdict(lambda: [0.0, 0.0])
        for i in f.baskets:
            b = book.baskets[i]
            on = pub.parent_on[b.id]
            if b.flexible_group is None:
                states.add(on)
            subs = 0.0
            for n, o in enumerate(b.orders):
                got = pub.sell_mw[o.id]
                if on and o.type == "SUBSTITUTABLECHILD":
                    subs += pub.sell_ratio[o.id]
                if not on and any(got.values()):
                    bad.append(f"order {o.id} sold without its parent")
                for leg in o.legs:
                    q = got[leg.product] * b.hours
                    s = q * (price[leg.product, b.start] - leg.price)
                    sold[leg.product, b.start] += got[leg.product]
                    pooled += s
                    mwh += q
                    if o.type != "PARENT":
                        c = child[(b.flexible_group, n) if b.flexible_group else (i, n)]
                        c[0] += s
                        c[1] += q
            if subs > 1.001:
                bad.append(f"basket {b.id}: substitutable shares add to {subs:.3f}")
            if on:
                for t in book.slots(b):
                    busy[b.unit, t].add(b.id)
        if len(states) > 1:
            bad.append(f"loop of basket {f.id} accepted in part")
        if pooled < -0.0101 * max(mwh, 1.0):
            bad.append(f"family of basket {f.id} accepted at a loss of {-pooled:.2f}")
        # Rounding each product of an order to whole MW can tip a tiny order below zero.
        bad += [f"child {k} accepted at a loss of {-s:.2f}" for k, (s, q) in child.items()
                if s < -0.0101 * q and -s > 5.0]
        for g in f.groups:
            run = [n for n, i in enumerate(g.baskets) if pub.parent_on[book.baskets[i].id]]
            if run and (run[-1] - run[0] + 1 != len(run) or len(run) < g.min_windows):
                bad.append(f"flexible group {g.id}: run of {len(run)} windows breaks its minimum of {g.min_windows}")
    bad += [f"unit {u} has {len(v)} baskets at {t:{FMT}}" for (u, t), v in busy.items() if len(v) > 1]
    bought: dict = defaultdict(float)
    for b in book.buys:
        bought[b.product, b.start] += pub.buy_mw[b.id]
        if not b.paradoxical_acceptance and pub.buy_mw[b.id] > 0 and price[b.product, b.start] > b.price + PENNY:
            bad.append(f"buy order {b.id} pays more than its limit")
    for k in book.keys:
        if abs(sold[k] - pub.cleared[stamp(k)]) > 0.5 or abs(bought[k] - pub.cleared[stamp(k)]) > 0.5:
            bad.append(f"{stamp(k)}: sold {sold[k]}, bought {bought[k]}, published {pub.cleared[stamp(k)]}")
    return bad


@dataclass
class PriceCheck:
    total: int
    equal: int
    within_25p: int
    cost_error: float  # our cost over NESO's, minus one, at NESO's volumes
    misses: dict[str, tuple[float, float]] = field(default_factory=dict)


def compare_prices(book: Book, pub: Published, ours: dict) -> PriceCheck:
    misses, near, cost, theirs = {}, 0, 0.0, 0.0
    for k, p in ours.items():
        q = pub.price[stamp(k)]
        w = pub.cleared[stamp(k)] * book.hours[k]
        cost += w * p
        theirs += w * q
        near += abs(p - q) <= 0.25
        if abs(p - q) > PENNY:
            misses[" ".join(stamp(k))] = (p, q)
    return PriceCheck(len(ours), len(ours) - len(misses), near, cost / theirs - 1 if theirs else 0.0, misses)


def check_prices(book: Book, pub: Published) -> PriceCheck:
    buy = {b.id: pub.buy_mw[b.id] / b.mw for b in book.buys if b.mw}
    p = solve_prices(book, pub.sell_ratio, buy, volumes={k: pub.cleared[stamp(k)] for k in book.keys})
    return compare_prices(book, pub, {k: round_price(v) for k, v in p.price.items()})


def check_reasons(book: Book, pub: Published) -> tuple[int, int]:
    """Rejection codes we give at NESO's prices and acceptances: how many agree, out of how many."""
    ours = reasons(book, {o: r for o, r in pub.sell_ratio.items() if r > 0}, {k: pub.price[stamp(k)] for k in book.keys})
    same = total = 0
    for (o, _), code in pub.reason.items():
        if code is not None and o in ours:
            total += 1
            same += ours[o] == code
    return same, total


@dataclass
class ClearingCheck:
    prices: PriceCheck
    welfare: float
    published_welfare: float
    bound: float
    mw_same: float        # share of NESO's accepted MW (h) that we accept from the same order
    unit_revenue_error: float  # mean absolute error of revenue per unit, over mean revenue


def compare_clearing(req: Request, book: Book, pub: Published, res: Response) -> ClearingCheck:
    ours = {(p.product, p.start): p.price for p in res.prices}
    mw = {o.order_id: o.mw for o in res.accepted}
    common = total = 0.0
    rev: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for b in book.baskets:
        for o in b.orders:
            for leg in o.legs:
                a, c = mw.get(o.id, {}).get(leg.product, 0.0), pub.sell_mw[o.id][leg.product]
                k = (leg.product, b.start)
                common += min(a, c) * b.hours
                total += c * b.hours
                rev[b.unit][0] += a * b.hours * ours[k]
                rev[b.unit][1] += c * b.hours * pub.price[stamp(k)]
    err = sum(abs(a - c) for a, c in rev.values()) / max(1.0, sum(abs(c) for _, c in rev.values()))
    return ClearingCheck(compare_prices(book, pub, ours), res.solver.welfare, published_welfare(book, pub),
                         res.solver.bound, common / total if total else 1.0, err)
