# Engine

`clear(request, options)` in [`clear.py`](../src/eac/engine/clear.py) runs four steps.

1. **[`book.py`](../src/eac/engine/book.py)** arranges the order book. A *family* is what is accepted or rejected together: a basket, a loop or a flexible group. Linked windows share a price.
2. **[`volumes.py`](../src/eac/engine/volumes.py)** picks the orders with a mixed-integer program (HiGHS).
3. **[`prices.py`](../src/eac/engine/prices.py)** sets the prices, given those orders.
4. **[`result.py`](../src/eac/engine/result.py)** rounds and gives a reason for each rejection.

The full mathematical formulation, with every constraint and heuristic, is in [formulation.md](formulation.md).

## Why two programs are enough

An order that would earn at the final prices may be rejected (NESO's "paradoxical rejection"), and most buy orders may pay more than their price. So almost any set of accepted orders has valid prices, and volumes can be chosen first.

The exception is a buy order that may not lose money. If the accepted orders need a price above its limit, that combination is ruled out and the volumes are chosen again, up to `max_price_cuts` times. This is a repair, not a proof: the result is valid, but the bound then refers to the last program solved. It did not happen in any real auction tested.

## Solving large auctions in two minutes

A 2026 auction has about 25,000 baskets and 12,000 yes/no choices.

- Children that ask more than NESO's best bid are left out: they can never add welfare.
- **Start:** solve the relaxation (about 2 seconds), keep the choices it settles, and solve for the rest.
- **Whole problem,** for 30% of the time. Small auctions finish here, with proof. Large ones get a tight bound.
- **Improve:** hold everything outside a stretch of 4 hours, re-solve it, move on; then 8, 12 and 16 hours.

`solver.gap` always compares with the bound of the whole problem.

## Prices

The linear program minimises procurement cost. Its shadow prices tell which constraints must stay tight for the cost to stay minimal; with those fixed, a quadratic program picks the least sum of squares.

## What-if runs

**Quick (the default).** `quick.simulate` starts from NESO's published result and decides again only the offer and the choices that cost little to change ([`local.py`](../src/eac/engine/local.py)). It takes about half a minute. How it works and how close it comes: [single-offer.md](single-offer.md).

**Heuristic (`--method heuristic`, optional).** A local search in Rust and a small exact problem. Faster, above all for many offers in one auction: [heuristic.md](heuristic.md).

**Full (`--full`).** `simulate` clears the auction as it was, then with the change starting from that solution, then as it was again starting from the changed one, and keeps the better of the two baselines. Without this, two runs of a large auction differ by more than most offers would cause. It takes about two and a half times the time limit.
