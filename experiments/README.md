# Validation sets

A faster way to simulate one offer has to be compared with something fixed. A set holds the cases, and its reference file holds the results of the full method on them.

| | |
|---|---|
| `sets/v1.json` | 40 made-up offers and 30 real units, on 10 days from December 2023 to November 2026 |
| `sets/v2.json` | 32 more offers and 24 units on 8 new days, half of them since April 2026, for judging only |
| `sets/*-reference.json` | the full method's results: two minutes per clearing, one thread |
| `sets/*-quick.json`, `sets/*-heuristic.json` | the results of the fast methods |
| `make_set.py` | drew the sets, with fixed random seeds |
| `offers.py` | turns an offer's short description into baskets |
| `reference.py` | computes the reference file (about 80 minutes on two cores) |
| `report.py` | prints the tables below |
| `judge.py` | runs a fast method on a set and compares it with the reference and NESO |
| `scratch.py` | clears whole auctions with the heuristic method |

**A published set is frozen.** `tests/test_experiment_sets.py` checks its fingerprint. To change anything, make the next version.

**The two halves of v1.** Five days are marked `tune` and five `test`. Choose rules and parameters on `tune` only, and look at `test` once, at the end.

**Made-up offers** (four a day) cover every service, six shapes and sizes from 5 to 300 MW, priced from well below to above that day's average price. Each is cleared twice: from scratch (`cold`), and starting from the day's own solution (`warm`).

**Real units** (two winners and one loser a day) are for the leave-one-out test: remove the unit, put its own offers back with the fast method, and compare with what NESO really gave it. For a fair test, the fast method must start from a clearing without the unit, not from NESO's published result, which already contains the answer.

## What the full method's results say

**Up to February 2026 it is a firm reference. Since Slow Reserve joined, in April 2026, it often is not.** Cold and warm differ only in where the solver starts, so their difference is the method's own uncertainty:

| Days | Offers | Sold something in either run | Volume within 5% in both runs |
|---|---|---|---|
| Up to February 2026 (7 days) | 28 | 23 | 22 |
| Since April 2026 (3 days) | 12 | 11 | 3 |

The nine offers that disagree:

| Offer | | Cold MW·h | Warm MW·h | Welfare, warm less cold |
|---|---|---|---|---|
| 2025-11-09-2 | 300 MW PBR, 12 hours or nothing | 3,600 | 0 | +£145 |
| 2026-05-28-1 | 5 MW PQR | 54 | 38 | +£222 |
| 2026-05-28-2 | 100 MW DMH | 692 | 552 | +£221 |
| 2026-05-28-3 | 100 MW PSR | 1,296 | 436 | +£278 |
| 2026-05-28-4 | 40 MW PBR, 12 hours or nothing | 480 | 0 | +£99 |
| 2026-08-20-1 | 300 MW NQR | 532 | 465 | −£387 |
| 2026-08-20-2 | 5 MW DRL and DRH | 200 | 160 | −£154 |
| 2026-08-20-4 | 100 MW PBR | 250 | 50 | −£140 |
| 2026-11-04-2 | 100 MW PSR | 600 | 372 | −£63 |

- These welfare differences are below 0.01% of the total. The solver cannot settle them in two minutes, and neither solution is clearly the right one: warm is better in five and cold in four.
- **Warm sold less in all nine.** A start without the offer seems to favour leaving it out. `eac simulate --full` starts this way.

**Real units.** The day's clearing gives 17 of the 20 winners NESO's volume within 5%, and nothing to all 10 losers. The three misses are on the days since April 2026.

**Our prices are lower than NESO's on the recent days.** Valued at the volumes NESO accepted, our prices cost this much more or less than the published ones:

| Day | |
|---|---|
| 2023-12-10, 2024-10-01, 2024-10-25 | 0.0% |
| 2025-01-21 | −0.4% |
| 2025-06-09 | +0.1% |
| 2025-11-09 | −1.2% |
| 2026-02-19 | −1.3% |
| 2026-05-28 | −2.7% |
| 2026-08-20 | −4.0% |
| 2026-11-04 | −13.9% |

The last figure is a share of a small net total, because DRH and DMH prices are negative. Most of the gap on the last two days is DRL: in two four-hour windows of each day, NESO's price is £10 to £20 above ours for the same 480 MW. A different choice of parent orders sets it. Why it falls on one side is not known.

## How a fast method is judged

1. **Settled offers** (cold and warm within 5%, or nothing sold in both: 31 of 40): its volume should be within 5% of either.
2. **Unsettled offers** (the nine above): its volume should fall between cold and warm.
3. **Real units:** how often its volume is within 5% of NESO's, against 27 of 30 for the full method. The start is a full clearing without the unit.

| | Settled offers | Unsettled offers | Real units | Real units, full method |
|---|---|---|---|---|
| Quick, v1 | 26 of 31 | 8 of 9 | 28 of 30 | 27 of 30 |
| Heuristic, v1 | 28 of 31 | 5 of 9 | 27 of 30 | 27 of 30 |
| Quick, **v2** | 16 of 19 | 11 of 13 | 18 of 24 | 23 of 24 |
| Heuristic, **v2** | 17 of 19 | 10 of 13 | 21 of 24 | 23 of 24 |

What it means: [single-offer.md](../docs/single-offer.md#how-close-it-is) and [heuristic.md](../docs/heuristic.md#how-close-it-is).

**Both sets have now been seen.** Another round of tuning needs new days for its final check.
