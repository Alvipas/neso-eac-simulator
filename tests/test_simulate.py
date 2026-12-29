import json

import pytest
from build import auction, basket, buy, order

from eac.cli import main
from eac.engine import Options, Request
from eac.simulate import edit, simulate, sweep

FAST = Options(time_limit=5)


def book():
    return Request.model_validate(auction([buy("DCL", 50, 20)], [
        basket("A", order("P", ("DCL", 0, 0)), order("C", ("DCL", 30, 4))),
        basket("B", order("P", ("DCL", 0, 0)), order("C", ("DCL", 30, 8)))]))


def mine(price):
    return [basket("ME", order("P", ("DCL", 0, 0)), order("C", ("DCL", 30, price)))]


def test_a_cheap_newcomer_moves_the_price_and_displaces():
    r = simulate(book(), mine(1), options=FAST)
    me = r["units"]["ME"]["after"]
    assert me["mwh"] == 120 and me["revenue"] == 120 * 4 and me["surplus"] == 120 * 3
    assert r["price_changes"] == [{"product": "DCL", "start": "2026-12-01T23:00Z", "before": 8.0, "after": 4.0, "change": -4.0}]
    assert r["other_units_mwh"] == {"B": -80.0, "A": -40.0}
    json.dumps(r)


def test_replace_and_remove():
    r = simulate(book(), [{**b, "unit": "A"} for b in mine(10)], ["A"], FAST)
    assert r["units"]["A"]["before"]["mwh"] == 120 and r["units"]["A"]["after"]["mwh"] == 80
    r = simulate(book(), remove_units=["B"], options=FAST)
    assert r["units"]["B"]["after"]["mwh"] == 0 and r["price_changes"][0]["after"] == 4.0


def test_edit_refuses_mistakes():
    with pytest.raises(ValueError, match="already has offers"):
        edit(book(), [{**b, "unit": "A"} for b in mine(1)])
    with pytest.raises(ValueError, match="made no offers"):
        edit(book(), remove_units=["Z"])
    with pytest.raises(ValueError, match="buys no DML"):
        edit(book(), [basket("ME", order("P", ("DML", 5, 1)))])


def test_sweep():
    rows = sweep(book(), mine(1), [0, 5, 20], options=FAST)
    assert [r["mwh"] for r in rows] == [120, 80, 0]


def test_command_line(tmp_path, capsys):
    path, out = tmp_path / "request.json", tmp_path / "response.json"
    path.write_text(book().model_dump_json())
    main(["clear", str(path), "--time-limit", "5", "--out", str(out)])
    assert json.loads(out.read_text())["prices"][0]["price"] == 8.0
    path.write_text("{}")
    with pytest.raises(SystemExit, match="eac: "):
        main(["clear", str(path)])
