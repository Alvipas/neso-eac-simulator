# The heuristic method

A third way to answer "what would this offer have won?", next to the quick method and the full one. A search written in Rust proposes several good solutions, and a small exact problem picks the best combination of them.

```sh
uv run eac simulate 2026-12-15 --offers examples/battery.json --method heuristic
uv run eac sweep 2026-12-15 --offers examples/battery.json --shifts -2 0 2 5 --method heuristic
uv run eac clear auction.json --method heuristic        # a whole auction, without NESO's result
```

For many offers in one auction, open it once from Python:

```python
from eac.simulate.heuristic import Auction

a = Auction(request, published.accepted())   # once per auction
a.simulate(offers)                           # the full report
a.result(offers)                             # only MWh and revenue, a little faster
```

It is optional: the quick method stays the default, and nothing else needs Rust.

## Install

The search is a separate package, `eac-search`, in [`search/`](../search).

- **Without a compiler:** on GitHub, open Actions, then the latest *search* run, and download the package for Windows or Linux under *Artifacts*. Unzip it and run `uv pip install eac_search-*.whl`. Later `uv sync` calls remove it again, so use `uv sync --inexact`.
- **With [Rust](https://rustup.rs):** `uv sync --extra heuristic` builds and installs it.

## The idea, and what it takes from EUPHEMIA

[EUPHEMIA](https://mercatoelettrico.org/portals/0/Documents/en-us/20201012EuphemiaPublicDescription.pdf) clears Europe's day-ahead power market. It is not a pure heuristic: an exact search, guided by a relaxed problem, is helped by local searches that put wrongly rejected blocks back in. This method uses the same parts in another order.

| EUPHEMIA | Here |
|---|---|
| Orders without conditions become one curve per hour | Each product and window becomes one curve: what one more MW would be worth |
| A relaxed problem guides the search | The same, to rank which choices are open |
| Reinsertion of paradoxically rejected blocks | The move *switch*, below |
| Branch and cut over the whole problem | A mixed-integer program over about 800 open families |

It works because of how this auction is built. NESO's bids are all simple steps, over 99% of child orders are for one product, and the 340 or so units only meet in the volume of each window. So the effect of any move is exact and takes microseconds to compute.

## How it works

1. **Start** from NESO's published choices. Without them, from a rounded relaxation.
2. **Search.** Four independent chains try 1,000 moves each. A move takes a few units out and lets each give its best answer to all the others: the most valuable set of its offers that do not overlap. It is kept if welfare grows, and at times if it falls by a few pounds. There are two kinds:
   - *Shake:* units that compete for the same window, or along a chain of windows (A could go where B is, and B where C is), answer again in a random order.
   - *Switch:* one offer, or all that a unit could sell in a stretch of the day, is put in at full size or taken out. Then the consequences are followed. Where there is too much, those that earn least answer again; where there is a hole, those that would earn most.
3. **Combine.** What all chains agree on is held. What they disagree on, the new offers, and the 800 families that the relaxation finds least decided are open, and HiGHS solves for the best combination, in 3 to 4 seconds at most. Shares of child orders are exact.
4. **Price** as in every other method.

"Least decided" is judged by the going price, the price that the dearest accepted offers ask, and net of what the same unit could earn elsewhere in those hours.

For an offer, steps 2 to 4 run with it, starting from the solution without it. What they improve elsewhere is given back to that solution, so that it does not look like an effect of the offer.

The exact definitions are in [formulation.md](formulation.md#77-search-and-combination). The code is in [`search/src`](../search/src) and [`heuristic.py`](../src/eac/engine/heuristic.py).

## How close it is

Measured on two [validation sets](../experiments/README.md). The settings were chosen on v1. Set v2 has eight new days, half of them since April 2026, and was run once, after the settings were fixed.

| | Heuristic, v1 | Heuristic, **v2 (unseen)** | Quick, **v2 (unseen)** |
|---|---|---|---|
| Made-up offers where the full method agrees with itself: volume within 5% of it | 28 of 31 | **17 of 19** | 16 of 19 |
| The other made-up offers: volume between the two full runs | 5 of 9 | **10 of 13** | 11 of 13 |
| Real units put back: volume within 5% of what NESO gave them | 27 of 30 | **21 of 24** | 18 of 24 |
| The same, for the full method | 27 of 30 | 23 of 24 | 23 of 24 |

- **On unseen days it is better than the quick method** overall, and much faster.
- **It is not as good as the full method on real units:** 21 against 23. All three misses are since November 2025: one unit sold 144 MW·h instead of none, and two sold a third less than they should.
- **Prices are too low on recent days,** with every method. On v2, the revenue of the real units adds up to £11,900 here, £11,800 with the quick method and £13,300 with the full one, and NESO paid £15,600. Trust volumes more than revenue.

**Whole auctions from scratch:** on the 18 days of both sets, welfare is between £204 below and £258 above that of the full method, on totals of millions.

## How fast it is

On two processor cores, with the auction already downloaded:

| | Heuristic | Quick | Full | Target |
|---|---|---|---|---|
| First offer in an auction | **15 s** | 30 s | about 5 min | 5 s |
| Each further offer | **5 to 7 s** | about 20 s | 2 to 5 min | 1 to 2 s |
| A whole auction from scratch | **9 to 24 s** | – | 2 min | 10 s |

The targets were missed. The search itself takes a second; the exact step takes most of the rest, and without it far more offers came out wrong. `--time-limit` sets its seconds: with 6 instead of 3, and a longer first search, 29 of 31 offers of v1 were right instead of 28.

## The report

It is the report of the other methods, with `"method": "heuristic"` and `runs`: how many of the independent chains sold something, and how much each sold, before the exact step. If they differ much, the auction has several solutions of nearly equal worth, and the answer is a range.

## Limits

- **No proof.** `status` is always `time_limit`. `bound` is the relaxation's: no solution can be worth more.
- **The chains repeat exactly** with the same seed, on any computer. The exact step stops by the clock, so the result can still differ a little between computers.
- **Not covered:** joined or substitutable buy orders, and flexible groups looped with other baskets. NESO has published none so far. The method refuses them, and the other two handle them.
- **Prices above a buyer's limit** are reported in `notes`, not repaired. No real auction tested has needed it.

## What was tried and dropped

- **The search alone.** It stops £200 to £400 short on the hardest days, where only 20 to 35 units moving together improve the solution. More time, more chains or more heat did not help. The combination step finds most of that in seconds.
- **Starting from nothing.** Up to £50,000 short. The relaxation is needed when there is no published result.
- **The worth of one more MW as the price signal.** Blocks fill Slow Reserve to the last MW, so one more is worth £0 and one less costs £74. The going price replaced it.
- **One chain per part of the day, merged at the end.** No better for the same work.
