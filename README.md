# neso-eac-simulator

Clears NESO's day-ahead ancillary service auction (the Enduring Auction Capability, EAC) from a JSON order book, and re-runs past auctions with your own offers in them.

It covers every product in the auction: DC, DM and DR (low and high), Quick Reserve, Balancing Reserve and Slow Reserve, from November 2023 to today, and Balancing Reserve's separate auction (March 2024 to October 2025).

## Install

```sh
uv sync
```

Python 3.11 or newer. The solver is [HiGHS](https://highs.dev) (`highspy`), which is free and installs with the package.

## Use

```sh
uv run eac fetch 2026-12-15                                # download an auction into data/
uv run eac request 2026-12-15 --out auction.json           # the same auction as a clearing request
uv run eac clear auction.json --out result.json            # accepted, rejected, prices
uv run eac replay 2026-12-01 --to 2026-12-07               # check the engine against NESO's results (seconds)
uv run eac replay 2026-12-15 --full                        # the same, clearing from the raw offers (minutes)
uv run eac simulate 2026-12-15 --offers examples/battery.json            # what your offers would have won (half a minute)
uv run eac sweep 2026-12-15 --offers examples/battery.json --shifts -2 0 2 5
```

`simulate` and `sweep` start from NESO's published result and only reconsider what your offer can affect ([how](docs/single-offer.md)). `--full` clears the whole auction again instead, in about five minutes. `--method heuristic` answers in 15 seconds, and in 5 to 7 for each further offer; it needs [one more package](docs/heuristic.md#install).

`--remove UNIT` takes a unit's real offers out, to replace them with yours. The day is the EFA day, from 23:00 the evening before.

From Python:

```python
from eac.engine import clear

result = clear({"buy_orders": [...], "baskets": [...]}, {"time_limit": 120})
result.prices, result.accepted, result.rejected
```

The JSON format is in [docs/protocol.md](docs/protocol.md).

## How close is it?

On auctions that were not used to build it:

- **Prices, given NESO's accepted volumes:** 99.3% equal to the penny (38 random auctions).
- **Clearing from the raw offers:** total welfare matches NESO's or slightly beats it. All prices are equal in Response-only auctions, 77 to 89% when Quick and Balancing Reserve joined, and 59% in the 2026 auctions with Slow Reserve (74% within £0.25), where many solutions are almost tied.

What that means for a simulation, and what is still unexplained: [docs/replication.md](docs/replication.md).

## Docs

| | |
|---|---|
| [market-introduction.md](docs/market-introduction.md) | start here: the products, who trades, when, and what is known before the auction |
| [protocol.md](docs/protocol.md) | the JSON request and response |
| [market-rules.md](docs/market-rules.md) | the auction's rules, and which are documented by NESO |
| [engine.md](docs/engine.md) | how the clearing is computed |
| [formulation.md](docs/formulation.md) | the optimisation problems in full, and the heuristics |
| [single-offer.md](docs/single-offer.md) | simulating one offer in half a minute, and how reliable it is |
| [heuristic.md](docs/heuristic.md) | the fastest method, a search in Rust: how it works, how close it is, how to install it |
| [replication.md](docs/replication.md) | how it compares with NESO's results, and the open questions |
| [data.md](docs/data.md) | NESO's files: what the columns mean, and their gaps |
| [experiments](experiments/README.md) | the fixed set of offers that a faster method is judged on |

## Tests

```sh
uv run pytest            # rules, and NESO's results on 8 real auctions (seconds)
uv run pytest -m slow    # clears real auctions from scratch (about 10 minutes)
```

Auction data in `tests/golden` is supported by National Energy SO Open Data, under the [NESO Open Data Licence](https://www.neso.energy/data-portal/neso-open-licence).
