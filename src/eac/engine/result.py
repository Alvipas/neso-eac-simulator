"""Step 3: round, and say why each order was rejected, in NESO's codes."""
from __future__ import annotations

import math
from collections import defaultdict

from .book import Book, Key
from .schema import BuyResult, OrderResult, PriceResult

EPS = 1e-6

REASONS = {
    11: "basket too expensive",
    12: "basket fine, but its looped baskets are too expensive",
    13: "another basket of the unit in the same window was worth more",
    14: "basket paradoxically rejected: it would have earned at these prices",
    21: "order too expensive",
    22: "parent order rejected",
    23: "another substitutable order of the basket was worth more",
    24: "order paradoxically rejected: it would have earned at these prices",
}


def round_price(p: float) -> float:
    """Up to the next penny, also below zero."""
    return math.ceil(round(p * 100, 4)) / 100 + 0.0


def round_sales(book: Book, sell: dict[str, float]) -> dict[str, dict[str, float]]:
    """Order -> product -> MW. Parents keep their size, children go to the nearest MW and
    substitutable children down."""
    out: dict[str, dict[str, float]] = {}
    for b in book.baskets:
        for o in b.orders:
            r = sell.get(o.id, 0.0)
            if r <= 0:
                continue
            if o.type == "PARENT" or r > 1 - EPS:
                out[o.id] = {leg.product: leg.mw for leg in o.legs}
            elif o.type == "CHILD":
                out[o.id] = {leg.product: float(math.floor(r * leg.mw + 0.5)) for leg in o.legs}
            else:
                out[o.id] = {leg.product: float(math.floor(r * leg.mw + EPS)) for leg in o.legs}
    return out


def round_purchases(book: Book, buy: dict[str, float], cleared: dict[Key, float]) -> dict[str, float]:
    """Nearest MW, and then NESO's marginal orders absorb what sales gained or lost by rounding."""
    by_key: dict[Key, list] = defaultdict(list)
    mw: dict[str, float] = {}
    for b in book.buys:
        r = buy.get(b.id, 0.0)
        mw[b.id] = b.mw if r > 1 - EPS else float(math.floor(r * b.mw + 0.5))
        by_key[b.product, b.start].append(b)
    for k, orders in by_key.items():
        miss = cleared.get(k, 0.0) - sum(mw[b.id] for b in orders)
        orders.sort(key=lambda b: b.price)
        if miss < 0:
            for b in orders:  # cheapest first
                cut = min(mw[b.id], -miss)
                mw[b.id] -= cut
                miss += cut
        elif miss > 0:
            for b in reversed(orders):  # dearest first
                add = min(b.mw - mw[b.id], miss)
                mw[b.id] += add
                miss -= add
            if miss > 0:
                mw[orders[0].id] += miss  # NESO's own rounding may exceed the bid too
    return mw


def _surplus(b, o, price: dict[Key, float]) -> float:
    return b.hours * sum(leg.mw * (price[leg.product, b.start] - leg.price) for leg in o.legs)


def reasons(book: Book, sell: dict[str, float], price: dict[Key, float]) -> dict[str, int]:
    """Code for every order that sold nothing."""
    on = {i for i, b in enumerate(book.baskets) if any(o.type == "PARENT" and sell.get(o.id, 0) > 0.5 for o in b.orders)}
    # What each accepted family earned, by the unit's half hours it occupies.
    earned: dict[tuple, float] = {}
    for f in book.families:
        taken = [i for i in f.baskets if i in on]
        total = sum(sell.get(o.id, 0.0) * _surplus(book.baskets[i], o, price) for i in taken for o in book.baskets[i].orders)
        for i in taken:
            for t in book.slots(book.baskets[i]):
                earned[f.unit, t] = total
    out: dict[str, int] = {}
    for f in book.families:
        best: dict[int, float] = {}
        for i in f.baskets:
            b = book.baskets[i]
            sub = 0.0
            total = 0.0
            for o in b.orders:
                s = _surplus(b, o, price)
                if o.type == "PARENT":
                    total += s
                elif o.type == "CHILD":
                    total += max(0.0, s)
                else:
                    sub = max(sub, s)
            best[i] = total + sub
        in_group = {i for g in f.groups for i in g.baskets}
        pooled = sum(s for i, s in best.items() if i not in in_group)
        for g in f.groups:
            pooled += max(sum(best[i] for i in g.baskets[a:z]) for a in range(len(g.baskets))
                          for z in range(a + min(g.min_windows, len(g.baskets)), len(g.baskets) + 1))
        for i in f.baskets:
            b = book.baskets[i]
            if i in on:
                won = [_surplus(b, o, price) for o in b.orders if o.type == "SUBSTITUTABLECHILD" and sell.get(o.id, 0) > 0]
                for o in b.orders:
                    if o.type == "PARENT" or sell.get(o.id, 0) > 0 or not any(leg.mw for leg in o.legs):
                        continue
                    s = _surplus(b, o, price)
                    if s <= EPS:
                        out[o.id] = 21
                    elif o.type == "SUBSTITUTABLECHILD" and won and max(won) >= s:
                        out[o.id] = 23
                    else:
                        out[o.id] = 24
                continue
            if best[i] <= EPS:
                code = 11
            elif pooled <= EPS and not f.groups:
                code = 12
            else:
                rivals = {earned[f.unit, t] for j in f.baskets for t in book.slots(book.baskets[j]) if (f.unit, t) in earned}
                code = 13 if rivals and sum(rivals) >= pooled else 14
            for o in b.orders:
                if o.type == "PARENT":
                    out[o.id] = code
                else:
                    out[o.id] = 21 if _surplus(b, o, price) <= EPS else 22
    return out


def order_results(book: Book, sell, mw, why) -> tuple[list[OrderResult], list[OrderResult]]:
    accepted, rejected = [], []
    for b in book.baskets:
        for o in b.orders:
            r = sell.get(o.id, 0.0)
            row = OrderResult(order_id=o.id, basket_id=b.id, unit=b.unit, ratio=round(r, 6),
                              mw=mw.get(o.id) or {leg.product: 0.0 for leg in o.legs}, reason=why.get(o.id))
            (accepted if r > 0 else rejected).append(row)
    return accepted, rejected


def price_results(book: Book, price: dict[Key, float], cleared: dict[Key, float]) -> list[PriceResult]:
    return [PriceResult(product=k[0], start=k[1], end=book.end[k], price=round_price(price[k]),
                        cleared_mw=cleared.get(k, 0.0)) for k in book.keys]


def buy_results(book: Book, buy: dict[str, float], mw: dict[str, float]) -> list[BuyResult]:
    return [BuyResult(order_id=b.id, ratio=round(buy.get(b.id, 0.0), 6), mw=mw[b.id]) for b in book.buys]
