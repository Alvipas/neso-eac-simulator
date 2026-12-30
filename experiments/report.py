"""How precise the full method is on a validation set, from its stored reference results.

    uv run python experiments/report.py experiments/sets/v1.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def main() -> None:
    path = Path(sys.argv[1])
    data = json.loads(path.read_text(encoding="utf-8"))
    ref = json.loads(path.with_name(path.stem + "-reference.json").read_text(encoding="utf-8"))

    print("## Days\n\n| Day | Status | Welfare short of the bound, £ | Cost at NESO's volumes: ours / NESO's |\n|---|---|---|---|")
    for day, r in ref["days"].items():
        s, c = r["solver"], r["cost_at_published_volumes"]
        print(f"| {day} | {s['status']} | {s['bound'] - s['welfare']:,.0f} | {c['ours'] / c['published'] - 1:+.2%} |")

    print("\n## Made-up offers: from scratch and from the day's solution\n")
    print("| Offer | What | Cold MW·h | Warm MW·h | Cold £ | Warm £ | Welfare, warm less cold £ |\n|---|---|---|---|---|---|---|")
    for o in data["offers"]:
        c, w = ref["offers"][o["id"]]["cold"], ref["offers"][o["id"]]["warm"]
        what = f"{o['mw']} MW {'+'.join(o['products'])} {o['shape']}"
        print(f"| {o['id']} | {what} | {c['mwh']:,.0f} | {w['mwh']:,.0f} | {c['revenue']:,.0f} | {w['revenue']:,.0f} "
              f"| {w['solver']['welfare'] - c['solver']['welfare']:+,.0f} |")

    print("\n## Real units: our clearing and NESO's\n")
    print("| Unit | Half | Ours MW·h | NESO MW·h | Ours £ | NESO £ |\n|---|---|---|---|---|---|")
    for u in data["units"]:
        r = ref["units"][u["id"]]
        print(f"| {u['id']} | {u['half']} | {r['mwh']:,.0f} | {u['published_mwh']:,.0f} | {r['revenue']:,.0f} | {u['published_revenue']:,.0f} |")

    pairs = [(ref["offers"][o["id"]]["cold"], ref["offers"][o["id"]]["warm"]) for o in data["offers"]]
    units = [(ref["units"][u["id"]], {"mwh": u["published_mwh"], "revenue": u["published_revenue"]}) for u in data["units"]]
    print()
    for name, rows in (("cold against warm", pairs), ("ours against NESO's", units)):
        sold = [(a, b) for a, b in rows if max(a["mwh"], b["mwh"]) > 0]
        close = sum(abs(a["mwh"] - b["mwh"]) <= 0.05 * max(a["mwh"], b["mwh"]) for a, b in sold)
        print(f"- {name}: {len(rows)} cases, {len(sold)} with sales, volume within 5% in {close}; "
              f"total MW·h {sum(a['mwh'] for a, _ in rows):,.0f} / {sum(b['mwh'] for _, b in rows):,.0f}, "
              f"total £ {sum(a['revenue'] for a, _ in rows):,.0f} / {sum(b['revenue'] for _, b in rows):,.0f}")


if __name__ == "__main__":
    main()
