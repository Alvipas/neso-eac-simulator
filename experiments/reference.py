"""Full clearings of every case of a validation set: what a faster method is compared with.

    uv run python experiments/reference.py experiments/sets/v1.json [--jobs 2]

Each day is cleared once as it was. Each offer is cleared twice, 120 seconds each: from scratch
(`cold`) and starting from the day's own solution (`warm`). The two differ, because a large auction
has many solutions of almost equal worth: no method can be asked to come closer than they are to each
other. Runs are kept in experiments/runs/ (git-ignored), so an interrupted call goes on where it was.
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import date
from functools import lru_cache
from pathlib import Path

from offers import UNIT, baskets

from eac.data.convert import convert
from eac.data.neso import load
from eac.engine import Options, Request, clear
from eac.simulate import edit
from eac.simulate.whatif import shares, unit_results

RUNS = Path(__file__).parent / "runs"
OPTIONS = Options(time_limit=120, threads=1)


@lru_cache(maxsize=1)
def auction(market: str, day: str):
    data, pub = convert(load(date.fromisoformat(day), market))
    return Request.model_validate(data), pub


def outcome(req: Request, res, unit: str) -> dict:
    u = unit_results(req, res).get(unit)
    if u is None:
        return {"mwh": 0.0, "revenue": 0.0, "surplus": 0.0, "by_product": {}}
    hours = {p.product: (p.end - p.start).total_seconds() / 3600 for p in res.prices}
    return {"mwh": round(u.mwh, 1), "revenue": round(u.revenue, 2), "surplus": round(u.surplus, 2),
            "by_product": {p: round(sum(at.values()) * hours[p], 1) for p, at in sorted(u.mw.items())}}


def solver(res) -> dict:
    s = res.solver
    return {"status": s.status, "welfare": s.welfare, "bound": s.bound, "procurement_cost": s.procurement_cost,
            "price_cuts": s.price_cuts, "seconds": round(s.seconds)}


def run(job: dict) -> str:
    path = RUNS / job["file"]
    if path.exists():
        return f"{job['file']} was there"
    req, pub = auction(job["market"], job["day"])
    if job["kind"] == "day":
        res = clear(req, OPTIONS)
        every = unit_results(req, res)
        price = {(p.product, p.start.strftime("%Y-%m-%dT%H:%M:%S")): p for p in res.prices}
        hours = {k: (p.end - p.start).total_seconds() / 3600 for k, p in price.items()}
        out = {"solver": solver(res), "start": shares(res),
               "units": {u: outcome(req, res, u) for u in job["units"]},
               # The level of our prices and NESO's, both at the volumes that NESO accepted.
               "cost_at_published_volumes": {
                   "ours": round(sum(p.price * pub.cleared[k] * hours[k] for k, p in price.items()), 2),
                   "published": round(sum(pub.price[k] * pub.cleared[k] * hours[k] for k in price), 2)},
               "units_with_sales": sum(u.mwh > 0 for u in every.values())}
    else:
        offer = job["offer"]
        changed = edit(req, baskets(offer, date.fromisoformat(offer["day"])))
        start = json.loads((RUNS / job["base"]).read_text())["start"] if job["kind"] == "warm" else None
        res = clear(changed, OPTIONS, start)
        out = {"solver": solver(res), **outcome(changed, res, UNIT)}
    RUNS.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(out), encoding="utf-8")
    tmp.replace(path)
    return f"{job['file']} {out['solver']['status']} {out['solver']['seconds']} s"


def jobs(data: dict) -> tuple[list[dict], list[dict]]:
    days, cases = {}, []
    for c in data["offers"] + data["units"]:
        key = (c["market"], c["day"])
        d = days.setdefault(key, {"kind": "day", "market": c["market"], "day": c["day"], "units": [],
                                  "file": f"day_{c['market']}_{c['day']}.json"})
        if "unit" in c:
            d["units"].append(c["unit"])
        else:
            cases += [{"kind": k, "market": c["market"], "day": c["day"], "offer": c, "base": d["file"],
                       "file": f"offer_{c['id']}_{k}.json"} for k in ("cold", "warm")]
    return list(days.values()), cases


def collect(data: dict) -> dict:
    days, cases = jobs(data)
    read = lambda name: json.loads((RUNS / name).read_text(encoding="utf-8"))
    out = {"version": data["version"], "time_limit": OPTIONS.time_limit, "days": {}, "offers": {}, "units": {}}
    for d in days:
        r = read(d["file"])
        r.pop("start")
        for u, v in r.pop("units").items():
            out["units"][f"{d['day']}-{u}"] = v
        out["days"][f"{d['market']} {d['day']}"] = r
    for c in cases:
        out["offers"].setdefault(c["offer"]["id"], {})[c["kind"]] = read(c["file"])
    return out


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("set", type=Path)
    a.add_argument("--jobs", type=int, default=2, help="clearings at the same time; no more than CPU cores (2)")
    a = a.parse_args()
    data = json.loads(a.set.read_text(encoding="utf-8"))
    for stage in jobs(data):  # the days first: the warm runs start from them
        with ProcessPoolExecutor(a.jobs) as pool:
            for f in as_completed([pool.submit(run, j) for j in stage]):
                print(f.result(), flush=True)
    out = a.set.with_name(a.set.stem + "-reference.json")
    rows = collect(data)
    lines = lambda d: ",\n".join(f"  {json.dumps(k)}: {json.dumps(v)}" for k, v in d.items())
    out.write_text("{" + f'"version": {rows["version"]}, "time_limit": {rows["time_limit"]},\n' + ",\n".join(
        f' "{part}": {{\n{lines(rows[part])}\n }}' for part in ("days", "offers", "units")) + "\n}\n", encoding="utf-8")
    print(f"written to {out}")


if __name__ == "__main__":
    main()
