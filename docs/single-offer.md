# Simulating one offer fast

"What would this offer have won?" takes about 30 seconds with the quick method, which `eac simulate` and `eac sweep` use by default. An optional [heuristic method](heuristic.md) takes half of that or less, and did better on unseen days. The full method (`--full`) clears the whole auction up to three times, in about 5 minutes.

**Idea:** one offer changes little of an auction, and NESO has published the result without it. So start from that result, and decide again only the offer and the choices that cost little to change.

## How it works

1. **Start from NESO's result.** Hold its yes/no choices and solve for the shares of child orders.
2. **Find what is cheap to change.** Without the yes/no conditions the whole auction solves in under a second. That gives the least it would cost to force each choice the other way.
3. **Solve with the offer in,** with the offer and the 400 cheapest choices free; then 1,000; then 1,000 at a time in stretches of 8 hours around the offer.
4. **Do the same without the offer,** so that improvements that have nothing to do with it count on both sides.
5. **Price both results,** as in a full clearing.

`sweep` does the part without the offer only once. The exact procedure is in [formulation.md](formulation.md#75-one-change-to-a-known-auction), and the code in [`quick.py`](../src/eac/simulate/quick.py) and [`local.py`](../src/eac/engine/local.py).

## How close it is

Measured on the [validation set](../experiments/README.md). The settings were chosen on one half and fixed before the other half was run, once.

| | Tuning half | Unseen half |
|---|---|---|
| Made-up offers where the full method agrees with itself: volume within 5% of it | 12 of 14 | **14 of 17** |
| The other made-up offers: volume between the two full runs | 5 of 6 | 3 of 3 |
| Real units put back: volume within 5% of what NESO gave them | 13 of 15 | **15 of 15** |
| The same, for the full method | 13 of 15 | 14 of 15 |
| Revenue on the offers of the first row, against the full method | −1% | −1% |
| Revenue of the real units, against NESO's | 0% | +8% |

- **On real units it looked as good as the full method** here. A second set of eight new days says otherwise: 18 of 24 units within 5% of NESO, against 23 for the full method. On its made-up offers the quick method got 16 of 19.
- **On made-up offers it missed the target** of 90% on the unseen half: 14 of 17 is 82%. The five misses over both halves are small, between 4 and 56 MW·h, and in four of the five the quick method sold less.
- **The +8% is one unit:** BARNB-1 on 19 February 2026 sold the right volume, at £2,680 instead of £2,007. Prices are less reliable than volumes, with either method.
- **It finds slightly less welfare** than the better of two full runs, by up to £1,141 on totals of millions.

**Speed,** on two CPU cores and an auction of December 2026 already downloaded: 31 seconds for one simulation, and 94 for a sweep of four prices, so about 20 for each further price. The targets were 30 and 15.

## When to use `--full`

- **Response-only auctions** (before Quick Reserve joined in December 2024). The full method solves these exactly, often in under half a minute per clearing.
- **Offers that matter,** as a second opinion. If the two methods disagree, the auction has several solutions of almost equal worth, and the honest answer is a range. This is common since April 2026.
- **Very large offers,** which can change more than the choices left free. The largest tested is 300 MW.
- **Auctions without a published result.** The quick method needs one to start from.

## What was tried and dropped

- **Choosing rivals by volume,** the first proposal: the closest baskets in the offer's own windows, up to twice its volume. It sold too little when displaced units could move to another product: 560 MW·h instead of 720 for a 30 MW battery.
- **A second start with the offer forced in.** Nearly always it ended at the same result or a worse one. What helped all-day blocks was more time with 1,000 free choices.
- **More free choices, or twice the time.** Volumes stayed almost the same.

## Limits that stay

- Rivals and NESO's bids do not react to the offer.
- The best solution is not proven: `status` is always `time_limit`, and `bound` comes from the relaxation. `welfare_tolerance` in the report is therefore larger than with `--full`.
- If NESO's file breaks our rules (a missing loop id, a unit in two baskets at once), the choices concerned are decided again, and `notes` in the report says so.
