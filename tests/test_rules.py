"""Hand-worked auctions, one rule each."""
import pytest
from build import auction, basket, buy, order, outcome

from eac.engine import clear


def run(*a, **kw):
    return outcome(clear(auction(*a, **kw), {"time_limit": 10}))


def test_marginal_child_is_cut_and_sets_the_price():
    price, sold, _ = run([buy("DCL", 24, 12)], [basket("A", order("P", ("DCL", 10, 3.5), id="p"), order("C", ("DCL", 20, 5), id="c"))])
    assert price["DCL"] == [5.0] and sold == {"p": {"DCL": 10}, "c": {"DCL": 14}}


def test_parent_is_all_or_nothing():
    price, sold, why = run([buy("DCL", 30, 12)], [
        basket("A", order("P", ("DCL", 20, 2), id="a")), basket("B", order("P", ("DCL", 20, 3), id="b")),
        basket("C", order("P", ("DCL", 10, 4), id="c"))])
    assert set(sold) == {"a", "c"} and price["DCL"] == [4.0]
    assert why == {"b": 14}  # cheaper than the price, but does not fit


def test_surplus_moves_from_child_to_parent():
    # The parent alone needs 10; with the child's gain the basket breaks even at 6.
    price, sold, _ = run([buy("DCL", 20, 9)], [basket("A", order("P", ("DCL", 10, 10), id="p"), order("C", ("DCL", 10, 2), id="c"))])
    assert set(sold) == {"p", "c"} and price["DCL"] == [6.0]


def test_child_needs_its_parent():
    _, sold, why = run([buy("DCL", 10, 9)], [basket("A", order("P", ("DCL", 10, 50), id="p"), order("C", ("DCL", 10, 2), id="c"))])
    assert not sold and why == {"p": 11, "c": 21}


def test_substitutable_children_share_one_capacity():
    price, sold, why = run([buy("DCL", 50, 9), buy("DCH", 50, 20)], [
        basket("A", order("P", ("DCL", 0, 0)), order("S", ("DCL", 30, 1), id="low"), order("S", ("DCH", 30, 1), id="high"))])
    assert sold["high"] == {"DCH": 30} and "low" not in sold


def test_one_ratio_for_all_products_of_an_order():
    price, sold, _ = run([buy("DCL", 5, 9), buy("DCH", 100, 9)], [
        basket("A", order("P", ("DCL", 0, 0)), order("C", ("DCL", 10, 1), ("DCH", 20, 1), id="c"))])
    assert sold["c"] == {"DCL": 5, "DCH": 10}


def test_a_unit_delivers_one_basket_at_a_time():
    _, sold, why = run([buy("DCL", 50, 9), buy("PQR", 50, 90)], [
        basket("A", order("P", ("DCL", 10, 1), id="response")), basket("A", order("P", ("PQR", 10, 1), id="reserve"))])
    # Worth (9 - 1) x 4 h = 32 GBP per MW against (90 - 1) x 0.5 h = 44.5.
    assert set(sold) == {"reserve"} and why["response"] == 11  # with nothing sold the price is 0, below its offer


def test_loop_is_taken_whole_and_pools_surplus():
    price, sold, _ = run([buy("DCL", 10, 9), buy("DCL", 10, 9, w=1)], [
        basket("A", order("P", ("DCL", 10, 12), id="x"), loop="L"), basket("A", order("P", ("DCL", 10, 2), id="y"), w=1, loop="L")])
    assert set(sold) == {"x", "y"}
    assert sum(price["DCL"]) == pytest.approx(14) and price["DCL"] == [7.0, 7.0]  # equal cost: the flattest prices


def test_overholding_at_zero():
    price, sold, _ = run([buy("DCL", 10, 9), buy("DCL", 5, 0)], [basket("A", order("P", ("DCL", 13, 1), id="p"))])
    assert sold["p"] == {"DCL": 13} and price["DCL"] == [1.0]


def test_negative_prices():
    price, sold, _ = run([buy("DRH", 10, 5)], [basket("A", order("P", ("DRH", 0, 0)), order("C", ("DRH", 20, -4), id="c"))])
    assert price["DRH"] == [-4.0]


def test_buy_order_that_may_not_lose_money_blocks_the_price():
    offers = lambda: [basket("A", order("P", ("PQR", 50, 20), id="p"))]
    _, sold, _ = run([buy("PQR", 30, 28), buy("PQR", 20, 15)], offers())
    assert set(sold) == {"p"}  # the 15 GBP order pays 20, as it is allowed to
    res = clear(auction([buy("PQR", 30, 28), buy("PQR", 20, 15, may_lose=False)], offers()), {"time_limit": 10})
    assert not res.accepted and res.solver.price_cuts >= 1 and not res.notes


def test_buy_side_families():
    price, sold, _ = run([buy("DCL", 10, 9, substitutability_family="f"), buy("DML", 10, 20, substitutability_family="f")], [
        basket("A", order("P", ("DCL", 0, 0)), order("C", ("DCL", 10, 1), id="dcl")),
        basket("B", order("P", ("DML", 0, 0)), order("C", ("DML", 10, 1), id="dml"))])
    assert "dml" in sold and "dcl" not in sold


def slow(unit, price, hours, group, least=4, mw=10, first=0, kind="P"):
    out = []
    for n in range(hours * 2):
        orders = [order("P", ("PSR", mw if kind == "P" else 0, price if kind == "P" else 0), id=f"{group}{n}")]
        if kind != "P":
            orders.append(order(kind, ("PSR", mw, price), id=f"{group}{n}c"))
        out.append(basket(unit, *orders, w=first + n, group=group, least=least))
    return out


def test_flexible_group_runs_at_least_its_minimum():
    buys = [buy("PSR", 10, 20 if n < 3 else 1, w=n) for n in range(8)]
    _, sold, _ = run(buys, slow("A", 5, 4, "g"))
    assert set(sold) == {"g0", "g1", "g2", "g3"}  # 3 good windows, and a fourth at a loss to reach 2 hours


def test_flexible_group_shorter_than_its_minimum_is_refused():
    buys = [buy("PSR", 10, 20, w=n) for n in range(4)]
    with pytest.raises(ValueError, match="group g has 4 windows, fewer than its minimum of 6"):
        run(buys, slow("A", 5, 2, "g", least=6))
    _, sold, _ = run(buys, slow("A", 5, 2, "g", least=4))  # exactly its minimum is fine
    assert len(sold) == 4


def test_flexible_group_keeps_one_volume():
    buys = [buy("PSR", 10 if n != 2 else 6, 20, w=n) for n in range(4)]
    _, sold, _ = run(buys, slow("A", 5, 2, "g", kind="C"))
    assert {v["PSR"] for v in sold.values() if v["PSR"]} == {6}


def test_linked_windows_clear_as_a_block():
    buys = [buy("PSR", 10, 20, w=n) for n in range(6)]
    link = [{"id": "L", "product": "PSR", "starts": [b["start"] for b in buys[2:]]}]
    offers = slow("A", 5, 3, "g") + slow("B", 1, 2, "h", mw=9)
    price, sold, _ = run(buys, offers, linked_windows=link)
    assert set(sold) == {f"g{n}" for n in range(6)}  # h covers the block only in part
    assert len(set(price["PSR"][2:])) == 1


def test_nothing_offered():
    price, sold, _ = run([buy("DCL", 10, 9)], [])
    assert price == {"DCL": [0.0]} and not sold


@pytest.mark.parametrize("break_it, words", [
    (lambda r: r["baskets"][0]["orders"].pop(0), "exactly one PARENT"),
    (lambda r: r["baskets"][0].update(service="Quick Reserve"), "not a Quick Reserve product"),
    (lambda r: r["baskets"].append(r["baskets"][0]), "more than once"),
    (lambda r: r["baskets"][0].update(end=r["baskets"][0]["start"]), "end must be after start"),
    (lambda r: r["baskets"][0].update(colour="red"), "Extra inputs"),
])
def test_bad_requests_are_refused(break_it, words):
    r = auction([buy("DCL", 10, 9)], [basket("A", order("P", ("DCL", 1, 1)), order("C", ("DCL", 1, 1)))])
    break_it(r)
    with pytest.raises(ValueError, match=words):
        clear(r)


def test_buys_and_sales_balance_after_rounding():
    res = clear(auction([buy("DCL", 7, 9), buy("DCH", 4, 9), buy("DCH", 3, 0)], [
        basket("A", order("P", ("DCL", 0, 0)), order("C", ("DCL", 3, 1), ("DCH", 7, 1))),
        basket("B", order("P", ("DCL", 5, 1)))]), {"time_limit": 10})
    sold = sum(sum(o.mw.values()) for o in res.accepted)
    assert sold > 0 and sold == sum(b.mw for b in res.buy_orders) == sum(p.cleared_mw for p in res.prices)


def test_reaching_the_gap_is_not_called_optimal():
    from eac.engine.volumes import status_of
    assert status_of(value=100.0, bound=100.0, gap=0.0, finished=True) == "optimal"
    assert status_of(value=100.0, bound=100.5, gap=0.01, finished=True) == "gap"
    assert status_of(value=100.0, bound=100.5, gap=0.01, finished=False) == "gap"
    assert status_of(value=100.0, bound=100.0, gap=0.01, finished=True) == "optimal"
    assert status_of(value=100.0, bound=103.0, gap=0.01, finished=False) == "time_limit"
    assert status_of(value=100.0, bound=103.0, gap=0.0, finished=False) == "time_limit"


def test_version_1_requests_still_work():
    r = auction([buy("DCL", 10, 9)], [basket("A", order("P", ("DCL", 10, 1)))])
    assert clear({**r, "schema_version": "1"}).schema_version == clear(r).schema_version == "1.1"
