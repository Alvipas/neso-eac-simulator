# JSON format

Version 1.1. The authority is [`src/eac/engine/schema.py`](../src/eac/engine/schema.py); unknown fields are refused. Times are ISO 8601; without an offset they are read as UTC. Prices are £/MW/h, and volumes MW.

## Request

```json
{
  "auction_id": "example",
  "buy_orders": [
    {"id": "B1", "product": "DCL", "start": "2026-12-01T23:00:00Z", "end": "2026-12-02T03:00:00Z", "mw": 24, "price": 12.0}
  ],
  "baskets": [
    {"id": "K1", "unit": "MYBESS-1", "service": "Response",
     "start": "2026-12-01T23:00:00Z", "end": "2026-12-02T03:00:00Z",
     "orders": [
       {"id": "S1", "type": "PARENT", "legs": [{"product": "DCL", "mw": 10, "price": 3.5}]},
       {"id": "S2", "type": "CHILD",  "legs": [{"product": "DCL", "mw": 20, "price": 5.0}]}
     ]}
  ]
}
```

| Field | | |
|---|---|---|
| `buy_orders` | required | NESO's demand. It sets the result as much as the offers do |
| `baskets` | required | the offers; may be empty |
| `linked_windows` | optional | `{"id", "product", "starts": [...]}`: windows that clear as one block, at one price |
| `price_limits` | optional | `{"Response": [-20, 999.99], ...}`; defaults in [market-rules.md](market-rules.md#prices) |
| `auction_id`, `notes` | optional | copied to the response |

**Buy order:** `id`, `product`, `start`, `end`, `mw`, `price`; optional `paradoxical_acceptance` (default `true`: it may pay more than its price), `substitutability_family` and `joined_family`.

**Basket:** `id`, `unit`, `service`, `start`, `end`, `orders`; optional `participant`, `loop_family` (baskets with the same value are taken together or not at all), `flexible_group` and `min_windows` (required together; always needed for Slow Reserve; a group with fewer windows than `min_windows` is refused).

**Order:** `id`, `type` (`PARENT`, `CHILD` or `SUBSTITUTABLECHILD`) and `legs`, one per product. All legs of an order share one accepted share. A basket has exactly one parent; give it 0 MW if nothing in the basket must be taken whole.

**Products:** `DCL DCH DML DMH DRL DRH` (Response, four-hour windows); `PQR NQR` (Quick Reserve), `PBR NBR` (Balancing Reserve) and `PSR NSR` (Slow Reserve), half-hour windows.

## Response

```json
{
  "prices": [{"product": "DCL", "start": "2026-12-01T23:00:00Z", "end": "2026-12-02T03:00:00Z", "price": 5.0, "cleared_mw": 24.0}],
  "accepted": [
    {"order_id": "S1", "basket_id": "K1", "unit": "MYBESS-1", "ratio": 1.0, "mw": {"DCL": 10.0}, "reason": null},
    {"order_id": "S2", "basket_id": "K1", "unit": "MYBESS-1", "ratio": 0.7, "mw": {"DCL": 14.0}, "reason": null}
  ],
  "rejected": [],
  "buy_orders": [{"order_id": "B1", "ratio": 1.0, "mw": 24.0}],
  "solver": {"status": "optimal", "welfare": 732.0, "bound": 732.0, "gap": 0.0, "procurement_cost": 480.0, "price_cuts": 0, "seconds": 0.01},
  "notes": []
}
```

- An order cut to part of its volume is under `accepted`, with `ratio` below 1. An accepted order can round to 0 MW.
- `solver.status` says why the solver stopped:
  - `optimal`: the welfare is proven to be the best possible.
  - `gap`: the `gap` option was reached. Better results may exist.
  - `time_limit`: time ran out.
- `solver.gap` is how far the welfare can be from the best possible, relative to the welfare.

Rejection reasons are NESO's codes:

| Code | Meaning |
|---|---|
| 11 | basket too expensive |
| 12 | basket fine, but its looped baskets are too expensive |
| 13 | another basket of the unit in the same window was worth more |
| 14 | basket paradoxically rejected: it would have earned at these prices |
| 21 | order too expensive |
| 22 | its parent was rejected |
| 23 | another substitutable order of the basket was worth more |
| 24 | order paradoxically rejected |

## Options

`time_limit` in seconds (120), `gap` to stop early at a relative gap (0), `threads` (0: the solver chooses), `max_price_cuts` (20).

`gap` is relative to the welfare of the whole auction, often millions of pounds, so 0.01 can be more than every seller earns together. Use it for a quick look at a whole auction. The quick and heuristic methods ignore it. Do not use it with `simulate --full` or `sweep --full`: the run that includes your offer starts without it, may already be within the gap, and then stops before trying it.

## Versions

- **1.1:** `solver.status` can be `gap`. Before, a result that only reached the gap was called `optimal`. Requests of version 1 are still accepted.
- **1:** first version.

## Offers file

`eac simulate` and `eac sweep` read a JSON list of baskets, as in the request. See [`examples/battery.json`](../examples/battery.json).

## Simulation report

`eac simulate` returns `units` (what the units of the offers sold before and after), `price_changes`, `procurement_cost`, `other_units_mwh`, `solver` for both runs, `welfare_tolerance` and `notes`. The quick method adds `"method": "quick"`. Its `solver.status` is always `time_limit`: it does not prove the best solution, and its `bound` comes from the relaxation ([single-offer.md](single-offer.md)). The same goes for `"method": "heuristic"`, which also adds `runs` ([heuristic.md](heuristic.md#the-report)).
