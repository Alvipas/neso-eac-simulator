"""NESO's published rows -> a clearing request, plus the published result to compare with.

What the columns really mean (checked on the data, see docs/data.md):
- a row of the sell table is one product of an order, not one order; the order is (basketID, productID)
- loopedBasketID names the loop, not a basket, and is only unique within a unit
- linked windows are only published in the results summary
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

TRACE = 1e-6
TYPE_ORDER = {"PARENT": 0, "CHILD": 1, "SUBSTITUTABLECHILD": 2}


@dataclass
class Published:
    """NESO's result, in the request's ids."""

    price: dict[tuple[str, str], float]            # product, start -> GBP/MW/h
    cleared: dict[tuple[str, str], float]
    sell_mw: dict[str, dict[str, float]]           # order -> product -> executed MW
    sell_ratio: dict[str, float]
    parent_on: dict[str, bool]                     # basket -> parent accepted
    buy_mw: dict[str, float]
    reason: dict[tuple[str, str], int | None]      # order, product -> rejection code

    def accepted(self) -> dict[str, float]:
        """Order -> accepted share, without the rejected."""
        return {o: r for o, r in self.sell_ratio.items() if r > 0}


def _id(v) -> str | None:
    return None if v is None else str(v)


def _hours(start: str, end: str) -> float:
    from datetime import datetime
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds() / 3600


def convert(raw: dict, infer_loops: bool = True) -> tuple[dict, Published]:
    notes: list[str] = []
    grouped: dict[int, dict[int, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for r in raw["sell_orders"]:
        grouped[r["basketID"]][r["productID"]].append(r)

    price = {(r["auctionProduct"], r["deliveryStart"]): r["clearingPrice"] or 0.0 for r in raw["results_summary"]}
    cleared = {(r["auctionProduct"], r["deliveryStart"]): r["clearedVolume"] or 0.0 for r in raw["results_summary"]}
    pub = Published(price, cleared, {}, {}, {}, {}, {})

    baskets = []
    for bid in sorted(grouped):
        orders = grouped[bid]
        rows = [r for legs in orders.values() for r in legs]
        head = rows[0]
        parents = [n for n, legs in orders.items() if legs[0]["orderType"] == "PARENT"]
        if len(parents) != 1:
            notes.append(f"basket {bid} left out: {len(parents)} parent orders")
            continue
        out = []
        for n in sorted(orders, key=lambda n: (TYPE_ORDER[orders[n][0]["orderType"]], n)):
            legs = sorted(orders[n], key=lambda r: r["auctionProduct"])
            oid = f"{bid}-{n}"
            out.append({"id": oid, "type": legs[0]["orderType"], "legs": [
                {"product": r["auctionProduct"], "mw": r["quantity"], "price": r["priceLimit"]} for r in legs]})
            pub.sell_mw[oid] = {r["auctionProduct"]: r["executedQuantity"] or 0.0 for r in legs}
            big = max(legs, key=lambda r: r["quantity"])  # rounding hurts the largest leg least
            pub.sell_ratio[oid] = (big["executedQuantity"] / big["quantity"]) if big["quantity"] else 0.0
            if big["status"] != "REJECTED" and pub.sell_ratio[oid] == 0:
                pub.sell_ratio[oid] = TRACE  # accepted, but rounded to 0 MW: it can still set the price
            for r in legs:
                pub.reason[oid, r["auctionProduct"]] = r["reasonRejected"]
        # In 2023-24 an accepted 0 MW parent is published with ratio 0 but status EXECUTED.
        pub.parent_on[str(bid)] = any(r["status"] != "REJECTED" for r in rows if r["orderType"] == "PARENT")
        pub.sell_ratio[f"{bid}-{parents[0]}"] = float(pub.parent_on[str(bid)])
        baskets.append({
            "id": str(bid), "unit": head["auctionUnit"], "participant": head["registeredAuctionParticipant"],
            "service": head["serviceType"], "start": head["deliveryStart"], "end": head["deliveryEnd"],
            "loop_family": None if head.get("loopedBasketID") is None else f"{head['auctionUnit']}:{head['loopedBasketID']}", "flexible_group": _id(head.get("flexibleGroupID")),
            "min_windows": head.get("minimumConsecutiveWindows"), "orders": out})

    if infer_loops:
        notes += _restore_loops(baskets, pub)

    buys = []
    for r in raw["buy_orders"]:
        buys.append({
            "id": str(r["orderID"]), "product": r["auctionProduct"], "start": r["deliveryStart"],
            "end": r["deliveryEnd"], "mw": r["quantity"], "price": r["price"],
            "paradoxical_acceptance": str(r["paradoxicallyAcceptanceAllowed"]).lower() == "true",
            "substitutability_family": _id(r.get("substitutabilityFamily")), "joined_family": _id(r.get("joinedFamily"))})
        pub.buy_mw[str(r["orderID"])] = r["executedQuantity"] or 0.0

    linked = defaultdict(list)
    for r in raw["results_summary"]:
        if r.get("linkedServiceWindowID") is not None:
            linked[r["auctionProduct"], r["linkedServiceWindowID"]].append(r["deliveryStart"])
    request = {
        "schema_version": "1", "auction_id": str(raw["auction_id"]), "buy_orders": buys, "baskets": baskets,
        "linked_windows": [{"id": f"{p}-{w}", "product": p, "starts": sorted(s)} for (p, w), s in sorted(linked.items())],
        "notes": notes}
    return request, pub


def _orders(b: dict) -> list:
    return [(o["type"], o["legs"]) for o in b["orders"]]


def _restore_loops(baskets: list[dict], pub: Published) -> list[str]:
    """Some files lack the loop ids of some baskets. It shows when an unlooped basket was accepted at
    a loss, which the rules forbid. Its loop is taken to be the unit's accepted baskets of the same
    service with consecutive basket ids around it, as loops are numbered in one go: first only those
    with the same orders and prices, and all of them if that does not cover the loss."""

    def surplus(b: dict) -> float:
        h = _hours(b["start"], b["end"])
        return sum(h * pub.sell_mw[o["id"]][leg["product"]] * (pub.price[leg["product"], b["start"]] - leg["price"])
                   for o in b["orders"] for leg in o["legs"])

    alone = {int(b["id"]): b for b in baskets if not b["loop_family"] and not b["flexible_group"]}
    losing = [i for i, b in alone.items() if pub.parent_on[b["id"]] and surplus(b) < -0.02 * _hours(b["start"], b["end"])
              * max(1.0, sum(v for o in b["orders"] for v in pub.sell_mw[o["id"]].values()))]
    fixed = 0
    for i in losing:
        if alone[i]["loop_family"]:
            continue
        for alike in (_orders, lambda b: None):
            run = [i]
            for step in (-1, 1):
                j = i + step
                while j in alone and pub.parent_on[str(j)] and not alone[j]["loop_family"] and all(
                        alone[j][k] == alone[i][k] for k in ("unit", "service")) and alike(alone[j]) == alike(alone[i]):
                    run.append(j)
                    j += step
            if sum(surplus(alone[j]) for j in run) > -0.01 * len(run):
                break
        for j in run:
            alone[j]["loop_family"] = f"inferred-{min(run)}"
        fixed += 1
    return [f"{fixed} loops missing from NESO's file were inferred from baskets accepted at a loss"] if fixed else []
