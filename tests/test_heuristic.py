"""The heuristic method: exact accounts, the auction's rules, and close to the exact solver."""
import json
import random
from dataclasses import replace

import numpy as np
import pytest
from build import auction, basket, buy, order

from eac.engine import Options, Request, clear, heuristic
from eac.engine.book import Book
from eac.engine.volumes import VolumeModel
from eac.simulate import edit, simulate
from eac.simulate.heuristic import Auction
from eac.simulate.whatif import shares

pytestmark = pytest.mark.skipif(not heuristic.available(), reason="needs the package eac-search")

FAST = heuristic.Effort(cycles=1, tries=300, chains=2, seconds=2.0)


def book():
    return Request.model_validate(auction([buy("DCL", 50, 20)], [
        basket("A", order("P", ("DCL", 0, 0)), order("C", ("DCL", 30, 4))),
        basket("B", order("P", ("DCL", 0, 0)), order("C", ("DCL", 30, 8)))]))


def mine(price, mw=30, unit="ME"):
    return [basket(unit, order("P", ("DCL", 0, 0)), order("C", ("DCL", mw, price)))]


def known(req):
    return shares(clear(req, Options(time_limit=8)))


def random_auction(seed):
    """Every kind of order, with a little too much on offer."""
    r = random.Random(seed)
    buys = [buy(p, r.randrange(30, 90, 5), r.randrange(10, 40), w=w) for p in ("PSR", "PBR") for w in range(6)]
    buys += [buy(p, 20, 0, w=w) for p in ("PSR", "PBR") for w in range(6)]
    baskets = []
    for u in range(14):
        unit, ask = f"U{u}", lambda: round(r.uniform(0, 20), 2)
        for k in range(r.randrange(1, 4)):
            kind = r.choice(("single", "loop", "loop", "run", "subs"))
            mw, w = r.randrange(5, 40), r.randrange(6)
            if kind == "single":
                baskets.append(basket(unit, order("P", ("PBR", mw, ask())), order("C", ("PBR", 9, ask())), w=w))
            elif kind == "subs":
                baskets.append(basket(unit, order("P", ("PBR", 0, 0)), order("S", ("PBR", mw, ask())), order("S", ("PBR", mw // 2, ask())), w=w))
            elif kind == "loop":
                price = ask()
                for x in r.sample(range(6), r.randrange(2, 5)):  # with gaps
                    baskets.append(basket(unit, order("P", ("PBR", mw, price)), w=x, loop=f"{unit}-{k}"))
            else:
                first, length = r.randrange(0, 3), r.randrange(2, 5)
                for x in range(first, min(6, first + length)):
                    baskets.append(basket(unit, order("P", ("PSR", mw if k else 0, ask())), order("C", ("PSR", 11, ask())), w=x,
                                          group=f"{unit}-{k}", least=2))
    return Request.model_validate(auction(buys, baskets))


@pytest.mark.parametrize("seed", range(30))
def test_as_good_as_the_exact_solver_on_random_auctions(seed):
    """The rules are checked too: the exact model refuses baskets that do not fit together."""
    req = random_auction(seed)
    exact, ours = clear(req, Options(time_limit=20)), heuristic.clear(req, FAST)
    assert exact.solver.status == "optimal"
    assert ours.solver.welfare <= exact.solver.welfare + 0.02
    assert ours.solver.welfare >= exact.solver.welfare * (1 - 1e-3)
    assert ours.solver.bound >= exact.solver.welfare - 0.02


@pytest.mark.parametrize("seed", range(8))
def test_the_search_counts_welfare_like_the_model(seed):
    """What the search says a solution is worth is never too much, and only a little less than the exact
    step finds for it: that step also balances the shares of tied children, which weigh a lot in so
    small a market."""
    req = random_auction(seed)
    s = heuristic.Search(Book(req))
    for welfare, _, taken in s.chains([], FAST):
        _, vol = heuristic.finish(req, s, taken)
        assert vol.welfare * (1 - 1e-2) <= welfare <= vol.welfare + 0.01


def test_the_same_seed_gives_the_same_search():
    s = heuristic.Search(Book(random_auction(3)))
    one, two = s.chains([], replace(FAST, threads=1)), s.chains([], replace(FAST, threads=2))
    assert one == two
    assert s.chains([], replace(FAST, seed=2)) != one


@pytest.mark.parametrize("remove", [(), ("U3", "U5")])
def test_an_extended_relaxation_is_the_relaxation(remove):
    req = random_auction(4)
    new = [basket("ME", order("P", ("PBR", 20, 3)), order("C", ("PBR", 9, 5)), w=w, loop="me") for w in (0, 2)]
    new += [basket("ME", order("P", ("PSR", 0, 0)), order("C", ("PSR", 30, 2)), w=w, group="g", least=2) for w in range(3, 6)]
    changed = edit(req, new, remove)
    offers = Book(req.model_copy(update={"baskets": changed.baskets[-len(new):]}))
    extended = heuristic.Relaxation(Book(req)).edit(offers, set(remove))
    assert extended.bound == pytest.approx(heuristic.Relaxation(Book(changed)).bound, abs=1e-6)


def test_same_report_as_the_other_methods():
    req = book()
    r, f = Auction(req, known(req), FAST).simulate(mine(1), effort=FAST), simulate(req, mine(1), options=Options(time_limit=8))
    assert r["method"] == "heuristic" and set(f) | {"method", "runs"} == set(r)
    assert r["units"] == f["units"] and r["price_changes"] == f["price_changes"] and r["other_units_mwh"] == f["other_units_mwh"]
    assert r["runs"] == {"count": 2, "sold": 2, "mwh": [120.0, 120.0]}
    json.dumps(r)


def test_a_large_block_pushes_many_out():
    """Nine small sellers, tied over both windows, have to go together."""
    buys = [buy("PBR", 90, 50, w=w) for w in (0, 1)]
    small = [basket(f"S{u}", order("P", ("PBR", 10, 10)), w=w, loop=f"s{u}") for u in range(9) for w in (0, 1)]
    req = Request.model_validate(auction(buys, small))
    r = Auction(req, known(req), FAST).simulate([basket("ME", order("P", ("PBR", 90, 5)), w=w) for w in (0, 1)], effort=FAST)
    assert r["units"]["ME"]["after"]["mwh"] == 90


def test_a_flexible_group_sells_one_run_only():
    buys = [buy("PSR", 40, 30 if w not in (2, 3) else 1, w=w) for w in range(6)]
    group = [basket("A", order("P", ("PSR", 40, 5)), w=w, group="g", least=2) for w in range(6)]
    r = heuristic.clear(Request.model_validate(auction(buys, group)), FAST)
    assert len(r.accepted) == 6  # 0-1 and 4-5 pay, and only one run joins them


def test_replace_a_unit_keeping_its_ids():
    req = book()
    old = [b.model_dump() for b in req.baskets if b.unit == "A"]
    old[0]["orders"][1]["legs"][0]["price"] = 10
    r = Auction(req, known(req), FAST).simulate(old, ["A"], FAST)
    assert r["units"]["A"]["before"]["mwh"] == 120 and r["units"]["A"]["after"]["mwh"] == 80


def test_remove_a_unit():
    req = book()
    r = Auction(req, known(req), FAST).simulate(remove_units=["B"], effort=FAST)
    assert r["units"]["B"]["after"]["mwh"] == 0 and r["price_changes"][0]["after"] == 4.0


def test_many_questions_to_one_auction():
    req = book()
    a = Auction(req, known(req), FAST)
    assert [row["mwh"] for row in a.sweep(mine(1), [0, 5, 20], effort=FAST)] == [120, 80, 0]
    one = a.result(mine(1), effort=FAST)
    assert (one.mwh, one.revenue, one.surplus) == (120, 480, 360)
    assert a.simulate(mine(1), effort=FAST)["units"]["ME"]["before"]["mwh"] == 0


def test_a_known_result_that_breaks_a_rule_is_only_a_start():
    two = [basket("A", order("P", ("PQR", 10, p)), id=k) for k, p in (("cheap", 1), ("dear", 3))]
    req = Request.model_validate(auction([buy("PQR", 20, 50)], two))
    a = Auction(req, {b.orders[0].id: 1.0 for b in req.baskets}, FAST)
    assert [b.id for b in a.search.baskets(a.taken)] == ["cheap"]


def test_what_it_does_not_know_is_refused():
    joined = [buy("DCL", 50, 20, joined_family="j"), buy("DCH", 50, 20, joined_family="j")]
    with pytest.raises(heuristic.Unsupported, match="joined"):
        heuristic.clear(auction(joined, mine(1)), FAST)


@pytest.mark.slow
@pytest.mark.parametrize("name", ["response-reserve_2025-02-11", "response-reserve_2026-09-20"])
def test_a_real_auction(name):
    from test_golden import auction as golden

    req, book, pub = golden(name)
    model = VolumeModel(book)
    model._int = np.array(model.integer)
    published = float(np.dot(model.cost, model._from_shares(model._highs(0), pub.accepted())))
    s = heuristic.Search(book, pub.accepted())
    start = s.chains(s.taken(pub.accepted()), replace(FAST, tries=0))[0][0]
    assert start == pytest.approx(published, rel=2e-4)
    scratch = heuristic.clear(req)
    assert published * (1 - 5e-4) <= scratch.solver.welfare <= scratch.solver.bound

    # The largest seller, replaced by itself, sells what NESO gave it.
    sold = {}
    for b in req.baskets:
        for o in b.orders:
            sold[b.unit] = sold.get(b.unit, 0.0) + b.hours * sum(pub.sell_mw[o.id].values())
    unit = max(sold, key=sold.get)
    r = Auction(req, pub.accepted()).simulate([b for b in req.baskets if b.unit == unit], [unit])
    assert r["units"][unit]["after"]["mwh"] == pytest.approx(sold[unit], rel=0.05)
