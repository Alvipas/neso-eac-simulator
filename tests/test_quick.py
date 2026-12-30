"""The quick simulation: it must hold what it should hold, and agree with a full clearing."""
import json

import pytest
from build import auction, basket, buy, order

from eac.engine import Options, Request, clear
from eac.engine.book import Book
from eac.engine.local import LocalModel
from eac.simulate import quick, simulate
from eac.simulate.whatif import shares

FAST = Options(time_limit=8)


def book():
    return Request.model_validate(auction([buy("DCL", 50, 20)], [
        basket("A", order("P", ("DCL", 0, 0)), order("C", ("DCL", 30, 4))),
        basket("B", order("P", ("DCL", 0, 0)), order("C", ("DCL", 30, 8)))]))


def mine(price, mw=30, unit="ME"):
    return [basket(unit, order("P", ("DCL", 0, 0)), order("C", ("DCL", mw, price)))]


def known(req):
    return shares(clear(req, FAST))


def test_same_report_as_the_full_method():
    req = book()
    q = quick.simulate(req, known(req), mine(1), options=FAST)
    f = simulate(req, mine(1), options=FAST)
    assert q["method"] == "quick"
    assert q["units"]["ME"]["after"]["mwh"] == 120 and q["units"]["ME"]["after"]["revenue"] == 480
    assert {k: q["other_units_mwh"][k] for k in "AB"} == {k: f["other_units_mwh"][k] for k in "AB"}
    assert [c["change"] for c in q["price_changes"]] == [c["change"] for c in f["price_changes"]] == [-4.0]
    json.dumps(q)


def test_an_all_or_nothing_block_pushes_others_out():
    """Two windows, taken together: the block has to displace both of A's baskets."""
    buys = [buy("PBR", 100, 50, w=w) for w in (0, 1)]
    a = [basket("A", order("P", ("PBR", 100, 10)), w=w, loop="a") for w in (0, 1)]
    req = Request.model_validate(auction(buys, a))
    new = [basket("ME", order("P", ("PBR", 100, 5)), w=w, loop="me") for w in (0, 1)]
    r = quick.simulate(req, known(req), new, options=FAST)
    assert r["units"]["ME"]["after"]["mwh"] == 100 and r["other_units_mwh"] == {"A": -100.0}


def test_replace_a_unit_keeping_its_ids():
    req = book()
    old = [b.model_dump() for b in req.baskets if b.unit == "A"]
    old[0]["orders"][1]["legs"][0]["price"] = 10
    r = quick.simulate(req, known(req), old, ["A"], FAST)
    assert r["units"]["A"]["before"]["mwh"] == 120 and r["units"]["A"]["after"]["mwh"] == 80


def test_remove_a_unit():
    req = book()
    r = quick.simulate(req, known(req), remove_units=["B"], options=FAST)
    assert r["units"]["B"]["after"]["mwh"] == 0 and r["price_changes"][0]["after"] == 4.0


def test_sweep():
    req = book()
    rows = quick.sweep(req, known(req), mine(1), [0, 5, 20], options=FAST)
    assert [r["mwh"] for r in rows] == [120, 80, 0]


def test_a_known_result_that_breaks_a_rule_is_repaired():
    """One unit in two baskets at once, as NESO's files show for GCAM01."""
    two = [basket("A", order("P", ("PQR", 10, p)), id=k) for k, p in (("cheap", 1), ("dear", 3))]
    req = Request.model_validate(auction([buy("PQR", 20, 50)], two))
    both_on = {b.orders[0].id: 1.0 for b in req.baskets}
    m = LocalModel(Book(req), both_on, set())
    assert m.repaired == {0, 1} and m.read(m.known).sell == {req.baskets[0].orders[0].id: 1.0}
    r = quick.simulate(req, both_on, [basket("ME", order("P", ("PQR", 10, 2)))], options=FAST)
    assert r["units"]["ME"]["after"]["mwh"] == 5 and "break a rule" in r["notes"][0]


def test_the_bound_is_never_below_the_welfare():
    req = book()
    r = quick.simulate(req, known(req), mine(1), options=FAST)
    assert all(s["bound"] >= s["welfare"] - 0.01 for s in r["solver"].values())


def test_mistakes_are_refused():
    req = book()
    with pytest.raises(ValueError, match="already has offers"):
        quick.simulate(req, known(req), mine(1, unit="A"))
    with pytest.raises(ValueError, match="appears more than once"):
        quick.simulate(req, known(req), [{**mine(1)[0], "id": req.baskets[0].id}])


@pytest.mark.slow
@pytest.mark.parametrize("name", ["response-reserve_2025-02-11", "response-reserve_2026-09-20"])
def test_a_real_unit_put_back_sells_what_neso_gave_it(name):
    """Replace the unit with the largest sales by itself: the way ids, loops and groups pass through."""
    from test_golden import auction as golden

    req, _, pub = golden(name)
    sold = {}
    for b in req.baskets:
        for o in b.orders:
            sold[b.unit] = sold.get(b.unit, 0.0) + b.hours * sum(pub.sell_mw[o.id].values())
    unit = max(sold, key=sold.get)
    r = quick.simulate(req, pub.accepted(), [b for b in req.baskets if b.unit == unit], [unit])
    assert r["units"][unit]["before"]["mwh"] == pytest.approx(sold[unit], rel=0.05)
    assert r["units"][unit]["after"]["mwh"] == pytest.approx(sold[unit], rel=0.05)
