"""Short ways to write small auctions."""
from datetime import datetime, timedelta, timezone

DAY = datetime(2026, 12, 1, 23, tzinfo=timezone.utc)
SERVICE = {"D": "Response", "Q": "Quick Reserve", "B": "Balancing Reserve", "S": "Slow Reserve"}
_n = 0


def _id(p):
    global _n
    _n += 1
    return f"{p}{_n}"


def _service(product):
    return "Response" if product[0] == "D" else SERVICE[product[1]]


def window(product, w):
    """Window number w: four hours for Response, half an hour for reserve."""
    h = 4 if product[0] == "D" else 0.5
    start = DAY + timedelta(hours=h * w)
    return {"start": start.isoformat(), "end": (start + timedelta(hours=h)).isoformat()}


def buy(product, mw, price, w=0, may_lose=True, **kw):
    return {"id": _id("b"), "product": product, "mw": mw, "price": price, "paradoxical_acceptance": may_lose,
            **window(product, w), **kw}


def order(kind, *legs, id=None):
    kind = {"P": "PARENT", "C": "CHILD", "S": "SUBSTITUTABLECHILD"}[kind]
    return {"id": id or _id("o"), "type": kind, "legs": [{"product": p, "mw": q, "price": c} for p, q, c in legs]}


def basket(unit, *orders, w=0, loop=None, group=None, least=None, id=None):
    p = orders[0]["legs"][0]["product"]
    return {"id": id or _id("k"), "unit": unit, "service": _service(p), "orders": list(orders), "loop_family": loop,
            "flexible_group": group, "min_windows": least, **window(p, w)}


def auction(buys, baskets, **kw):
    return {"buy_orders": buys, "baskets": baskets, **kw}


def outcome(res):
    price = {}
    for p in res.prices:
        price.setdefault(p.product, []).append(p.price)
    return price, {o.order_id: o.mw for o in res.accepted}, {o.order_id: o.reason for o in res.rejected}
