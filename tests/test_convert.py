from eac.data.convert import convert
from eac.data.neso import _normalise, day_start_utc
from datetime import date

W = {"deliveryStart": "2026-02-10T00:00:00", "deliveryEnd": "2026-02-10T00:30:00"}


def row(basket, n, kind, product, mw, price, sold, status="EXECUTED", loop=None, reason=None):
    return {"auctionID": 1, "registeredAuctionParticipant": "X", "auctionUnit": "U", "basketID": basket,
            "serviceType": "Quick Reserve", "orderID": basket * 100 + n, "orderType": kind, "auctionProduct": product,
            "productID": n, "quantity": mw, "priceLimit": price, "loopedBasketID": loop, "acceptanceRatio": 0.0,
            "status": status, "executedQuantity": sold, "clearingPrice": 1.0, "reasonRejected": reason, **W}


def raw(sell):
    summary = [{"auctionID": 1, "auctionProduct": p, "clearedVolume": 0.0, "clearingPrice": 1.0, **W} for p in ("PQR", "NQR")]
    return {"auction_id": 1, "sell_orders": sell, "buy_orders": [], "results_summary": summary}


def test_rows_with_the_same_product_id_are_one_order():
    req, pub = convert(raw([row(7, 1, "PARENT", "PQR", 0, 0, 0), row(7, 2, "CHILD", "PQR", 10, 2, 10), row(7, 2, "CHILD", "NQR", 4, 0, 4)]))
    parent, child = req["baskets"][0]["orders"]
    assert [leg["product"] for leg in child["legs"]] == ["NQR", "PQR"] and pub.sell_mw["7-2"] == {"NQR": 4, "PQR": 10}
    assert parent["type"] == "PARENT" and pub.parent_on["7"]


def test_loop_ids_belong_to_a_unit_and_missing_ones_are_inferred():
    req, _ = convert(raw([row(7, 1, "PARENT", "PQR", 5, 0, 5, loop=3)]))
    assert req["baskets"][0]["loop_family"] == "U:3"
    sell = [row(8, 1, "PARENT", "PQR", 5, 2, 5), row(9, 1, "PARENT", "PQR", 5, 0, 5)]
    sell[1].update(deliveryStart="2026-02-10T00:30:00", deliveryEnd="2026-02-10T01:00:00")
    data = raw(sell)
    data["results_summary"].append({**data["results_summary"][0], "deliveryStart": "2026-02-10T00:30:00"})
    req, _ = convert(data)
    assert {b["loop_family"] for b in req["baskets"]} == {"inferred-8"} and req["notes"]


def test_text_archives_are_normalised():
    got = _normalise({"_id": 1, "auctionID": "2766", "quantity": "1.0", "deliveryStart": "2026-06-30 22:00:00", "loopedBasketID": ""})
    assert got == {"auctionID": 2766, "quantity": 1.0, "deliveryStart": "2026-06-30T22:00:00", "loopedBasketID": None}


def test_efa_day_starts_at_23_local():
    assert day_start_utc(date(2026, 7, 1)).hour == 22 and day_start_utc(date(2026, 12, 1)).hour == 23
