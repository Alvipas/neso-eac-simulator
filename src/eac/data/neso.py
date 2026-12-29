"""Download past auctions from NESO's open data portal, with a local cache.

One auction is stored as one gzipped JSON file with the raw rows of three tables:
sell orders, buy orders and the results summary.
"""
from __future__ import annotations

import gzip
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

API = "https://api.neso.energy/api/3/action/"
PAGE = 32000  # the portal returns at most this many rows per query
LONDON = ZoneInfo("Europe/London")

# Market -> dataset on the portal. Until delivery on 29 October 2025, Balancing Reserve had its own auction.
DATASETS = {"response-reserve": "eac-auction-results", "balancing-reserve": "eac-br-auction-results"}
TABLES = ("sell_orders", "buy_orders", "results_summary")


class QueryRefused(RuntimeError):
    pass


def cache_dir() -> Path:
    return Path(os.environ.get("EAC_DATA_DIR", "data"))


def _get(action: str, **params) -> dict:
    url = API + action + "?" + urllib.parse.urlencode(params)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=180) as r:
                return json.load(r)["result"]
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429:
                raise QueryRefused(f"NESO refused the query ({e.code}): {e.read()[:300]!r}") from e
            error = e
        except (urllib.error.URLError, TimeoutError) as e:
            error = e
        time.sleep(2 ** (attempt + 1))
    raise RuntimeError(f"NESO's data portal did not answer: {error}")


_catalog: dict[str, dict[str, str]] = {}


def catalog(market: str) -> dict[str, str]:
    """Resource name -> id. Read from the portal, because NESO archives files under new ids."""
    if market not in _catalog:
        res = _get("datapackage_show", id=DATASETS[market])["resources"]
        _catalog[market] = {r["name"]: r["id"] for r in res}
    return _catalog[market]


def _candidates(market: str, table: str, day: date) -> list[str]:
    """Files that may hold `day`: archives by month or financial year, then the live file."""
    months = {f"{d.year}{d.month:02d}" for d in (day, day - timedelta(days=1))}
    years = {f"fy{d.year if d.month >= 4 else d.year - 1}" for d in (day, day - timedelta(days=1))}
    archive, live = [], []
    for name, rid in catalog(market).items():
        if table not in name or "daily" in name:
            continue
        tag = re.search(r"_(\d{6}|fy\d{4})_\(archive\)", name)
        if tag is None:
            live.append(rid)
        elif tag[1] in months | years:
            archive.append(rid)
    return archive + live


def _query(resource: str, where: str) -> list[dict]:
    rows: list[dict] = []
    while True:
        q = f'SELECT * FROM "{resource}" WHERE {where} ORDER BY "_id" LIMIT {PAGE} OFFSET {len(rows)}'
        page = _get("datastore_search_sql", sql=q)["records"]
        rows += page
        if len(page) < PAGE:
            return rows


_INT = {"auctionID", "orderID", "basketID", "productID", "loopedBasketID", "flexibleGroupID",
        "minimumConsecutiveWindows", "substitutabilityFamily", "joinedFamily", "linkedServiceWindowID",
        "reasonRejected"}
_FLOAT = {"quantity", "price", "priceLimit", "acceptanceRatio", "executedQuantity", "clearingPrice", "clearedVolume"}


def _normalise(row: dict) -> dict:
    """Some archives (July 2026, for one) hold every column as text; make all of them alike."""
    out = {}
    for k, v in row.items():
        if k in ("_id", "_full_text", "orderEntryTime"):
            continue
        if v == "" or v is None:
            v = None
        elif k in _INT:
            v = int(float(v))
        elif k in _FLOAT:
            v = float(v)
        elif k in ("deliveryStart", "deliveryEnd"):
            v = v.replace(" ", "T")[:19]
        out[k] = v
    return out


def _auction_rows(resource: str, auction: int) -> list[dict]:
    try:
        return _query(resource, f'"auctionID" = {auction}')
    except QueryRefused:  # auctionID stored as text
        return _query(resource, f"\"auctionID\" IN ('{auction}', '{auction}.0')")


def day_start_utc(day: date) -> datetime:
    """An EFA day runs from 23:00 local time on the eve."""
    eve = day - timedelta(days=1)
    return datetime(eve.year, eve.month, eve.day, 23, tzinfo=LONDON).astimezone(timezone.utc)


def _dedupe(rows: list[dict], keys: tuple[str, ...]) -> list[dict]:
    seen, out = set(), []
    for r in map(_normalise, rows):
        k = tuple(r[c] for c in keys)
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def download(day: date, market: str = "response-reserve") -> dict:
    start = day_start_utc(day).strftime("%Y-%m-%dT%H:%M:%S")
    summary, auction = [], None
    for rid in _candidates(market, "results_summary", day):
        hit = _query(rid, f"\"deliveryStart\" = '{start}'")
        if hit:
            auction = int(hit[0]["auctionID"])
            summary += _auction_rows(rid, auction)
    if auction is None:
        raise LookupError(f"No {market} auction published for {day}")
    tables = {"results_summary": _dedupe(summary, ("auctionProduct", "deliveryStart"))}
    for table, keys in (("sell_orders", ("orderID", "auctionProduct", "deliveryStart")),
                        ("buy_orders", ("orderID", "auctionProduct", "deliveryStart"))):
        rows = [r for rid in _candidates(market, table, day) for r in _auction_rows(rid, auction)]
        if not rows:
            raise LookupError(f"NESO publishes no {table} for {market} on {day}")
        tables[table] = _dedupe(rows, keys)
    return {"day": day.isoformat(), "market": market, "auction_id": auction, **tables}


def load(day: date, market: str = "response-reserve", refresh: bool = False) -> dict:
    """The raw rows of one auction, from the cache when it is there."""
    path = cache_dir() / market / f"{day}.json.gz"
    if path.exists() and not refresh:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return json.load(f)
    raw = download(day, market)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=6) as f:
        json.dump(raw, f, separators=(",", ":"))
    tmp.replace(path)
    return raw
