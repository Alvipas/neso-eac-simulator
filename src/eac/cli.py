"""Command line: eac fetch | request | clear | replay | simulate | sweep."""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from datetime import date, timedelta
from pathlib import Path


def _read(path: str):
    if path == "-":
        return json.load(sys.stdin)
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def _write(data, path: str | None) -> None:
    text = data if isinstance(data, str) else json.dumps(data, indent=1)
    if path is None:
        sys.stdout.write(text + "\n")
    elif path.endswith(".gz"):
        with gzip.open(path, "wt", encoding="utf-8") as f:
            f.write(text)
    else:
        Path(path).write_text(text + "\n", encoding="utf-8")


def _options(a, seconds: float = 120.0):
    from .engine import Options
    return Options(time_limit=a.time_limit or seconds, gap=a.gap, threads=a.threads)


def _auction(a, day: date):
    from .data.convert import convert
    from .data.neso import load
    return convert(load(day, a.market))


def fetch(a) -> None:
    from .data.neso import load
    day = a.day
    while day <= (a.to or a.day):
        try:
            raw = load(day, a.market)
            print(f"{day} auction {raw['auction_id']}: {len(raw['sell_orders'])} sell rows, {len(raw['buy_orders'])} buy orders")
        except LookupError as e:
            print(e, file=sys.stderr)
        day += timedelta(days=1)


def request(a) -> None:
    _write(json.dumps(_auction(a, a.day)[0]), a.out)


def _effort(a, usual):
    from dataclasses import replace
    return replace(usual, threads=a.threads, **({"seconds": a.time_limit} if a.time_limit else {}))


def clear_(a) -> None:
    from .engine import clear, heuristic
    if a.method == "heuristic":
        res = heuristic.clear(_read(a.request), _effort(a, heuristic.Effort()))
    else:
        res = clear(_read(a.request), _options(a))
    _write(res.model_dump_json(indent=1), a.out)


def replay_(a) -> None:
    from . import replay
    from .engine import Request, clear
    from .engine.book import Book
    rows, day = [], a.day
    while day <= (a.to or a.day):
        try:
            data, pub = _auction(a, day)
        except LookupError as e:
            print(e, file=sys.stderr)
            day += timedelta(days=1)
            continue
        req = Request.model_validate(data)
        book = Book(req)
        broken = replay.check_rules(book, pub)
        p = replay.check_prices(book, pub)
        same, total = replay.check_reasons(book, pub)
        row = {"day": str(day), "market": a.market, "rules_broken": broken, "prices_equal": p.equal, "prices": p.total,
               "price_misses": p.misses, "reasons_equal": same, "reasons": total, "notes": data["notes"]}
        line = f"{day}  rules broken {len(broken)}  prices {p.equal}/{p.total}  reasons {same / max(total, 1):.1%}"
        if a.full:
            c = replay.compare_clearing(req, book, pub, clear(req, _options(a)))
            row["clearing"] = {
                "welfare": c.welfare, "published_welfare": round(c.published_welfare, 2), "bound": c.bound,
                "prices_equal": c.prices.equal, "prices_within_25p": c.prices.within_25p,
                "mw_same": round(c.mw_same, 4), "unit_revenue_error": round(c.unit_revenue_error, 4)}
            line += (f"  | full: welfare {c.welfare - c.published_welfare:+.0f} on {c.published_welfare:.0f}, "
                     f"prices {c.prices.equal} equal, {c.prices.within_25p} within 25p, MW {c.mw_same:.1%} the same, "
                     f"unit revenue off by {c.unit_revenue_error:.1%}")
        print(line, flush=True)
        rows.append(row)
        day += timedelta(days=1)
    if a.out:
        _write(rows, a.out)


def _question(a):
    """The auction, NESO's result, the offers and the units to take out."""
    from .engine import Request
    data, pub = _auction(a, a.day)
    return Request.model_validate(data), pub.accepted(), _read(a.offers) if a.offers else [], a.remove or []


def simulate_(a) -> None:
    from .simulate import heuristic, quick, simulate
    req, known, offers, gone = _question(a)
    if a.method == "full":
        out = simulate(req, offers, gone, _options(a))
    elif a.method == "heuristic":
        out = heuristic.Auction(req, known, _effort(a, heuristic.BASE)).simulate(offers, gone, _effort(a, heuristic.OFFER))
    else:
        out = quick.simulate(req, known, offers, gone, _options(a, quick.SECONDS))
    _write(out, a.out)


def sweep_(a) -> None:
    from .simulate import heuristic, quick, sweep
    req, known, offers, gone = _question(a)
    if a.method == "full":
        out = sweep(req, offers, a.shifts, gone, _options(a))
    elif a.method == "heuristic":
        out = heuristic.Auction(req, known, _effort(a, heuristic.BASE)).sweep(offers, a.shifts, gone, _effort(a, heuristic.OFFER))
    else:
        out = quick.sweep(req, known, offers, a.shifts, gone, _options(a, quick.SECONDS))
    _write(out, a.out)


def main(argv: list[str] | None = None) -> None:
    top = argparse.ArgumentParser(prog="eac", description=__doc__)
    sub = top.add_subparsers(dest="command", required=True)

    def command(name, run, text, day=True, solver=False, to=False):
        p = sub.add_parser(name, help=text, description=text)
        p.set_defaults(run=run)
        if day:
            p.add_argument("day", type=date.fromisoformat, help="delivery day (EFA day), YYYY-MM-DD")
            p.add_argument("--market", choices=("response-reserve", "balancing-reserve"), default="response-reserve",
                           help="balancing-reserve: its separate auction, up to 29 October 2025")
        if to:
            p.add_argument("--to", type=date.fromisoformat, help="last day of a range")
        if solver:
            p.add_argument("--time-limit", type=float, help="solver seconds (120; quick 25; heuristic: 3 to 4 for each exact step)")
            p.add_argument("--gap", type=float, default=0.0, help="stop at this relative gap (0)")
            p.add_argument("--threads", type=int, default=0, help="0: let the solver choose")
        p.add_argument("--out", help="write here instead of the screen (.gz to compress)")
        return p

    command("fetch", fetch, "download auctions to the cache", to=True)
    command("request", request, "print a past auction as a clearing request")
    p = command("clear", clear_, "clear a request", day=False, solver=True)
    p.add_argument("request", help="JSON file, or - for standard input")
    p.add_argument("--method", choices=("exact", "heuristic"), default="exact",
                   help="heuristic: a good solution in seconds, without proof (docs/heuristic.md)")
    p = command("replay", replay_, "check the engine against NESO's published result", solver=True, to=True)
    p.add_argument("--full", action="store_true", help="also clear from the raw offers (minutes)")
    for name, run, text in (("simulate", simulate_, "clear a past auction with your offers in it"),
                            ("sweep", sweep_, "the same offers at several price levels")):
        p = command(name, run, text, solver=True)
        p.add_argument("--offers", required=name == "sweep", help="JSON file with a list of baskets")
        p.add_argument("--method", choices=("quick", "heuristic", "full"), default="quick",
                       help="quick (default) and heuristic start from NESO's result; heuristic needs the package "
                            "eac-search; full clears the whole auction again (minutes)")
        p.add_argument("--full", dest="method", action="store_const", const="full", help="the same as --method full")
        p.add_argument("--remove", action="append", metavar="UNIT", help="take this unit's own offers out (repeatable)")
        if name == "sweep":
            p.add_argument("--shifts", type=float, nargs="+", required=True, help="GBP/MW/h added to every price")
    a = top.parse_args(argv)
    try:
        a.run(a)
    except (ValueError, LookupError, RuntimeError, OSError) as e:
        sys.exit(f"eac: {e}")


if __name__ == "__main__":
    main()
