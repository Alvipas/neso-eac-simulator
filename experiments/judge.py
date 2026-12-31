"""Judge a fast method on a validation set.

    uv run python experiments/judge.py experiments/sets/v2.json --method heuristic
    uv run python experiments/judge.py experiments/sets/v2.json --method heuristic --report

Offers are compared with the two full clearings in the reference file. Real units are the leave-one-out
test: clear the auction in full without the unit, put its own offers back with the fast method, and
compare with what NESO gave it. NESO's own result is not used as the start there: it holds the answer.
"""
from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import date
from functools import lru_cache
from pathlib import Path

from offers import UNIT, baskets
from reference import OPTIONS, RUNS, auction, outcome

from eac.engine import Options, clear
from eac.engine.schema import SERVICE_OF
from eac.simulate import edit, heuristic, quick
from eac.simulate.whatif import shares

QUICK = Options(time_limit=quick.SECONDS, threads=1)


@lru_cache(maxsize=1)
def opened(market: str, day: str) -> heuristic.Auction:
    req, pub = auction(market, day)
    return heuristic.Auction(req, pub.accepted())


def by_quick(req, known, add, unit) -> dict:
    both, before, after, steps = quick._run(req, known, add, (), QUICK, False)
    return {**outcome(both, after, unit), "welfare": after.solver.welfare, "welfare_before": before.solver.welfare,
            "steps_mwh": [round(sum(s.sell.get(o.id, 0.0) * leg.mw * b.hours for b in both.baskets if b.unit == unit
                                    for o in b.orders for leg in o.legs), 1) for s in steps]}


def by_heuristic(a: heuristic.Auction, add, unit) -> dict:
    r = a.simulate(add)
    after = r["units"][unit]["after"]
    hours = lambda p: 4 if SERVICE_OF[p] == "Response" else 0.5
    return {**{k: after[k] for k in ("mwh", "revenue", "surplus")},
            "by_product": {p: round(sum(at.values()) * hours(p), 1) for p, at in sorted(after["mw"].items())},
            "welfare": r["solver"]["after"]["welfare"], "welfare_before": r["solver"]["before"]["welfare"], "runs": r["runs"]["mwh"]}


def run(case: dict, method: str) -> str:
    path = RUNS / f"{method}_{case['id']}.json"
    if path.exists():
        return f"{case['id']} was there"
    req, pub = auction(case["market"], case["day"])
    if "unit" in case:
        unit, add = case["unit"], [b for b in req.baskets if b.unit == case["unit"]]
        req = edit(req, remove_units=[unit])
        start = RUNS / f"without_{case['id']}.json"
        if not start.exists():
            start.write_text(json.dumps(shares(clear(req, OPTIONS))), encoding="utf-8")
        known = json.loads(start.read_text(encoding="utf-8"))
    else:
        unit, add, known = UNIT, baskets(case, date.fromisoformat(case["day"])), pub.accepted()
    t = time.perf_counter()
    if method == "quick":
        out = by_quick(req, known, add, unit)
    elif "unit" in case:
        out = by_heuristic(heuristic.Auction(req, known), add, unit)
    else:   # the auction is opened once for all its offers
        out = by_heuristic(opened(case["market"], case["day"]), add, unit)
    out["seconds"] = round(time.perf_counter() - t, 1)
    path.write_text(json.dumps(out), encoding="utf-8")
    return f"{case['id']} {out['mwh']} MWh {out['seconds']} s"


def close(a: float, b: float) -> bool:
    return abs(a - b) <= 0.05 * max(abs(a), abs(b))


def report(data: dict, ref: dict, got: dict) -> None:
    print("| Offer | Half | Ours MW·h | Cold | Warm | Ours £ | Cold | Warm | s |\n|---|---|---|---|---|---|---|---|---|")
    for o in data["offers"]:
        if o["id"] in got:
            q, c, w = got[o["id"]], ref["offers"][o["id"]]["cold"], ref["offers"][o["id"]]["warm"]
            print(f"| {o['id']} | {o['half']} | {q['mwh']:,.0f} | {c['mwh']:,.0f} | {w['mwh']:,.0f} | {q['revenue']:,.0f} "
                  f"| {c['revenue']:,.0f} | {w['revenue']:,.0f} | {q['seconds']:.0f} |")
    print("\n| Unit | Half | Ours MW·h | Full | NESO | Ours £ | Full | NESO |\n|---|---|---|---|---|---|---|---|")
    for u in data["units"]:
        if u["id"] in got:
            q, f = got[u["id"]], ref["units"][u["id"]]
            print(f"| {u['id']} | {u['half']} | {q['mwh']:,.0f} | {f['mwh']:,.0f} | {u['published_mwh']:,.0f} "
                  f"| {q['revenue']:,.0f} | {f['revenue']:,.0f} | {u['published_revenue']:,.0f} |")
    print()
    for half in ("tune", "test"):
        offers = [(got[o["id"]], ref["offers"][o["id"]]["cold"], ref["offers"][o["id"]]["warm"])
                  for o in data["offers"] if o["half"] == half and o["id"] in got]
        units = [(got[u["id"]], ref["units"][u["id"]], u) for u in data["units"] if u["half"] == half and u["id"] in got]
        if not offers + units:
            continue
        firm = [(q, c, w) for q, c, w in offers if close(c["mwh"], w["mwh"])]
        loose = [(q, c, w) for q, c, w in offers if not close(c["mwh"], w["mwh"])]
        good = sum(close(q["mwh"], c["mwh"]) or close(q["mwh"], w["mwh"]) for q, c, w in firm)
        inside = sum(0.95 * min(c["mwh"], w["mwh"]) <= q["mwh"] <= 1.05 * max(c["mwh"], w["mwh"]) for q, c, w in loose)
        total = lambda rows, k: sum(r[k] for r in rows)
        print(f"- {half}, settled offers: {good} of {len(firm)} within 5%; revenue £{total([q for q, _, _ in firm], 'revenue'):,.0f} "
              f"against £{total([c for _, c, _ in firm], 'revenue'):,.0f} and £{total([w for _, _, w in firm], 'revenue'):,.0f}")
        print(f"- {half}, unsettled offers: {inside} of {len(loose)} between cold and warm")
        print(f"- {half}, real units: ours {sum(close(q['mwh'], u['published_mwh']) for q, _, u in units)} and full "
              f"{sum(close(f['mwh'], u['published_mwh']) for _, f, u in units)} of {len(units)} within 5% of NESO; revenue "
              f"£{total([q for q, _, _ in units], 'revenue'):,.0f}, £{total([f for _, f, _ in units], 'revenue'):,.0f}, "
              f"NESO £{sum(u['published_revenue'] for _, _, u in units):,.0f}")
        seconds = sorted(q["seconds"] for q, *_ in offers + units)
        print(f"- {half}, seconds per case: median {seconds[len(seconds) // 2]:.0f}, most {seconds[-1]:.0f}")


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("set", type=Path)
    a.add_argument("--method", choices=("quick", "heuristic"), required=True)
    a.add_argument("--half", choices=("tune", "test"), help="only this half")
    a.add_argument("--report", action="store_true", help="print the stored results")
    a.add_argument("--jobs", type=int, default=1)
    a = a.parse_args()
    data = json.loads(a.set.read_text(encoding="utf-8"))
    store = a.set.with_name(f"{a.set.stem}-{a.method}.json")
    got = json.loads(store.read_text(encoding="utf-8")) if store.exists() else {}
    if not a.report:
        cases = [c for c in data["offers"] + data["units"] if a.half in (None, c["half"])]
        with ProcessPoolExecutor(a.jobs) as pool:
            for f in as_completed([pool.submit(run, c, a.method) for c in cases]):
                print(f.result(), flush=True)
        got |= {c["id"]: json.loads((RUNS / f"{a.method}_{c['id']}.json").read_text(encoding="utf-8")) for c in cases}
        store.write_text("{\n" + ",\n".join(f" {json.dumps(k)}: {json.dumps(got[k])}" for k in sorted(got)) + "\n}\n", encoding="utf-8")
    report(data, json.loads(a.set.with_name(a.set.stem + "-reference.json").read_text(encoding="utf-8")), got)


if __name__ == "__main__":
    main()
