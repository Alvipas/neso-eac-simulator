"""The order book in the shape both optimisation models need.

A *family* is what is accepted or rejected together: one basket, a set of looped baskets, or a
flexible group (which may also be looped). A *segment* is a set of windows of a flexible group that
stand or fall together: one window, or all the windows of a linked window.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime

from .schema import DEFAULT_LIMITS, SERVICE_OF, SLOT, Basket, BuyOrder, Request, SellOrder

Key = tuple[str, datetime]  # product, window start


@dataclass
class Group:
    """A flexible group. `baskets[i]` belongs to segment `segment_of[i]`."""

    id: str
    baskets: list[int]
    min_windows: int
    segments: list[list[int]] = field(default_factory=list)

    @property
    def rigid(self) -> bool:
        """The group can only be taken whole."""
        return len(self.segments) == 1 or self.min_windows >= len(self.baskets)


@dataclass
class Family:
    id: str
    unit: str
    baskets: list[int]
    groups: list[Group]


class Book:
    def __init__(self, req: Request):
        self.req = req
        self.baskets: list[Basket] = req.baskets
        self.buys: list[BuyOrder] = req.buy_orders
        self.limits = {**DEFAULT_LIMITS, **req.price_limits}

        self.hours: dict[Key, float] = {}
        self.end: dict[Key, datetime] = {}
        for b in self.buys:
            self.hours[b.product, b.start], self.end[b.product, b.start] = b.hours, b.end
        for b in self.baskets:
            for o in b.orders:
                for leg in o.legs:
                    self.hours[leg.product, b.start], self.end[leg.product, b.start] = b.hours, b.end
        self.keys: list[Key] = sorted(self.hours, key=lambda k: (k[0], k[1]))

        self.link: dict[Key, str] = {}
        for w in req.linked_windows:
            for s in w.starts:
                if (w.product, s) in self.hours:
                    self.link[w.product, s] = w.id
        # One price per product and window; the windows of a linked window share theirs.
        self.price_index: dict[Key, int] = {}
        names: dict[tuple, int] = {}
        for k in self.keys:
            name = (k[0], "link", self.link[k]) if k in self.link else k
            self.price_index[k] = names.setdefault(name, len(names))
        self.n_prices = len(names)

        self.best_bid: dict[Key, float] = defaultdict(float)  # nothing is worth more than this
        for b in self.buys:
            if b.mw > 0:
                self.best_bid[b.product, b.start] = max(self.best_bid[b.product, b.start], b.price)

        size: dict[str, int] = defaultdict(int)
        for t in self.link.values():
            size[t] += 1
        self.link_size = size
        self.blocked: set[int] = set()  # baskets that cover a linked window only in part
        for b in self.baskets:
            if b.flexible_group is None and any(size.get(self.link.get((leg.product, b.start)), 0) > 1
                                                for o in b.orders for leg in o.legs):
                raise ValueError(f"basket {b.id}: its window is linked to others, so it must belong to a flexible group")
        self.families = self._families()

    def limit(self, product: str) -> tuple[float, float]:
        return self.limits[SERVICE_OF[product]]

    def slots(self, b: Basket) -> list[datetime]:
        out, t = [], b.start
        while t < b.end:
            out.append(t)
            t += SLOT
        return out

    def _families(self) -> list[Family]:
        root = list(range(len(self.baskets)))

        def find(i: int) -> int:
            while root[i] != i:
                root[i] = root[root[i]]
                i = root[i]
            return i

        first: dict[tuple, int] = {}
        members: dict[str, list[int]] = defaultdict(list)
        for i, b in enumerate(self.baskets):
            if b.flexible_group is not None:
                members[b.flexible_group].append(i)
            for tag in (("loop", b.loop_family), ("flex", b.flexible_group)):
                if tag[1] is not None:
                    root[find(i)] = find(first.setdefault(tag, i))
        by_root: dict[int, list[int]] = defaultdict(list)
        for i in range(len(self.baskets)):
            by_root[find(i)].append(i)

        groups = {g: self._group(g, m) for g, m in members.items()}
        out = []
        for ids in by_root.values():
            b0 = self.baskets[ids[0]]
            if any(self.baskets[i].unit != b0.unit for i in ids):
                raise ValueError(f"baskets looped with {b0.id} belong to different units")
            tags = dict.fromkeys(self.baskets[i].flexible_group for i in ids)
            out.append(Family(b0.id, b0.unit, ids, [groups[t] for t in tags if t is not None]))
        return out

    def _group(self, gid: str, ids: list[int]) -> Group:
        ids = sorted(ids, key=lambda i: self.baskets[i].start)
        bs = [self.baskets[i] for i in ids]
        shape = [[(o.type, [(leg.product, leg.mw) for leg in o.legs]) for o in b.orders] for b in bs]
        for a, b, sa, sb in zip(bs, bs[1:], shape, shape[1:]):
            if a.end != b.start:
                raise ValueError(f"flexible group {gid}: its windows are not consecutive")
            if sa != sb:
                raise ValueError(f"flexible group {gid}: its baskets may differ only in price")
        if len({b.min_windows for b in bs}) != 1:
            raise ValueError(f"flexible group {gid}: its baskets disagree on min_windows")
        if len(bs) < bs[0].min_windows:
            raise ValueError(f"flexible group {gid} has {len(bs)} windows, fewer than its minimum of {bs[0].min_windows}")
        g = Group(gid, ids, bs[0].min_windows)
        last = None
        for i, b in zip(ids, bs):
            tag = next((self.link[k] for o in b.orders for leg in o.legs
                        if (k := (leg.product, b.start)) in self.link), None)
            if tag is not None and tag == last:
                g.segments[-1].append(i)
            else:
                g.segments.append([i])
            last = tag
        # A linked window that the group covers only in part can never be delivered as a block.
        for seg in g.segments:
            b = self.baskets[seg[0]]
            tag = next((self.link[k] for o in b.orders for leg in o.legs
                        if (k := (leg.product, b.start)) in self.link), None)
            if tag is not None and len(seg) < self.link_size[tag]:
                self.blocked |= set(seg)
        return g

    def cost(self, b: Basket, o: SellOrder) -> float:
        """GBP asked for the whole order over its window."""
        return b.hours * sum(leg.mw * leg.price for leg in o.legs)

    def worth(self, b: Basket, o: SellOrder) -> float:
        """The most NESO's bids could value the whole order."""
        return b.hours * sum(leg.mw * self.best_bid[leg.product, b.start] for leg in o.legs)
