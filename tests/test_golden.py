"""Real auctions, as NESO published them (tests/golden, NESO Open Data Licence)."""
import gzip
import json
from pathlib import Path

import pytest

from eac import replay
from eac.data.convert import convert
from eac.engine import Request, clear
from eac.engine.book import Book

GOLDEN = Path(__file__).parent / "golden"
# file: (rules broken by NESO's own result, prices that differ, lowest share of equal rejection codes)
DAYS = {
    "balancing-reserve_2024-03-20": (0, 0, 0.99),
    "balancing-reserve_2025-06-15": (0, 0, 0.99),
    "response-reserve_2023-11-10": (0, 0, 0.99),
    "response-reserve_2024-07-01": (0, 0, 0.99),
    "response-reserve_2025-02-11": (0, 0, 0.99),
    "response-reserve_2026-02-10": (1, 0, 0.99),  # one 13 GBP loss from rounding a small order
    "response-reserve_2026-09-20": (0, 0, 0.97),
    "response-reserve_2026-11-10": (0, 0, 0.95),
}


def auction(name):
    with gzip.open(GOLDEN / f"{name}.json.gz", "rt", encoding="utf-8") as f:
        data, pub = convert(json.load(f))
    req = Request.model_validate(data)
    return req, Book(req), pub


@pytest.mark.parametrize("name", DAYS)
def test_published_result(name):
    broken, off, codes = DAYS[name]
    _, book, pub = auction(name)
    assert len(replay.check_rules(book, pub)) == broken
    prices = replay.check_prices(book, pub)
    assert prices.total - prices.equal <= off, prices.misses
    same, total = replay.check_reasons(book, pub)
    assert same / total >= codes


@pytest.mark.slow
@pytest.mark.parametrize("name", ["balancing-reserve_2024-03-20", "balancing-reserve_2025-06-15", "response-reserve_2023-11-10"])
def test_small_auctions_clear_exactly(name):
    req, book, pub = auction(name)
    c = replay.compare_clearing(req, book, pub, clear(req, {"time_limit": 180}))
    assert c.prices.equal == c.prices.total
    assert c.welfare == pytest.approx(c.published_welfare, abs=1.0)


@pytest.mark.slow
@pytest.mark.parametrize("name", ["response-reserve_2025-02-11", "response-reserve_2026-09-20"])
def test_large_auctions_are_near_optimal(name):
    req, book, pub = auction(name)
    res = clear(req, {"time_limit": 120})
    assert res.solver.gap < 1e-3
    assert res.solver.welfare > replay.published_welfare(book, pub) * (1 - 1e-3)


@pytest.mark.slow
def test_a_result_within_the_gap_is_not_called_optimal():
    req, _, _ = auction("response-reserve_2025-02-11")
    res = clear(req, {"time_limit": 120, "gap": 0.01})
    assert res.solver.status == "gap" and 0 < res.solver.gap <= 0.01
