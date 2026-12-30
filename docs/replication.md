# How close to NESO?

Measured in December 2026 on 38 auctions picked at random and **not used to find any rule** (`eac replay DAY`), and full clearings of 18 of them (`eac replay DAY --full`, two minutes each on two CPU cores).

## Prices, given NESO's accepted volumes

| Auctions | Days | Days with every price equal | Prices equal |
|---|---|---|---|
| Response only | 6 | 6 | 216 of 216 |
| + Quick Reserve | 7 | 7 | 924 of 924 |
| + Balancing Reserve | 6 | 6 | 1,368 of 1,368 |
| + Slow Reserve | 13 | 9 | 4,162 of 4,212 |
| Balancing Reserve's own auction | 6 | 6 | 576 of 576 |

Equal means within a penny. Rejection codes agree for 98% of the rejected rows.

## Full clearing from the raw offers

| Auctions | Days | Prices equal | Prices within £0.25 | NESO's accepted MW that we accept from the same order | Error in revenue per unit |
|---|---|---|---|---|---|
| Response only | 3 | 100% | 100% | 99–100% | 0–0.4% |
| Balancing Reserve's own auction | 3 | 97% | 97% | 96–100% | 0–1.3% |
| + Quick Reserve | 3 | 89% | 93% | 97–99% | 0.7–4% |
| + Balancing Reserve | 3 | 77% | 86% | 91–96% | 3–10% |
| + Slow Reserve | 6 | 59% | 74% | 86–94% | 7–14% |

The revenue error is the sum of absolute errors per unit over total revenue.

Welfare was never more than £15 below NESO's, on totals of £0.04 to 10.6 million, and usually equal or above. It was 0.37% above on 24 April 2026, when 16 loop ids were missing from NESO's file ([data.md](data.md#gaps)), and at most 0.13% above on the others.

**Why prices differ when welfare does not.** Large auctions have many solutions of almost equal worth, and a parent order taken here or there moves a price by pounds. NESO's own algorithm keeps the first of equal solutions it finds, and stops at a time limit. So:

- Trust totals, and a unit's volume and revenue, more than one half hour's price.
- In a what-if run, trust the result of your own unit most, but check the period. On 40 test offers, two runs from different starting points agreed on the volume within 5% for 22 of the 23 that sold something up to February 2026, and for only 3 of 11 since April 2026. An offer that is taken whole or not at all can flip between the two ([experiments](../experiments/README.md)). `welfare_tolerance` in the report is how much welfare the solver may have left on the table: effects smaller than that are not reliable.

## Rules found in the data

None of these is in NESO's documents. Counts are over the first 18 auctions studied; the 38 above confirm them.

1. **Ties go to the flattest prices.** When several price sets cost NESO the same, it publishes the one with the least sum of squares. Without this rule 191 to 212 of 228 prices matched on winter days of 2025–26; with it, 226 to 228.
2. **A flexible group's run must not gain by dropping windows at either end,** while the rest is still at least the minimum long. In five auctions with Slow Reserve, none of about 5,500 such cuts would have gained, and 60 were exactly at zero. Stricter versions (no loss over any block of the minimum length) are broken often.
3. **Orders rounded to 0 MW still set prices.** They are published as `PARTIALLY_EXECUTED` with 0 MW.

## Open questions

- **7 December 2026:** unit GCAM01 has a Response and a Slow Reserve basket accepted in the same hours. The rules forbid it, and it is the only case seen.
- **Welfare above NESO's** by up to 0.13% in some auctions of 2026: NESO's solver stopping early, loops missing from its files, or a rule not found yet.
- **26 November 2026:** Slow Reserve prices differ in 37 windows, at a cost within 0.03% of NESO's. The published volumes are rounded, which probably hides which price set was cheapest.
