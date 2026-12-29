# Market rules

What the engine enforces, and where each rule comes from. **Documented** rules are in NESO's [algorithm description](https://www.neso.energy/document/282401/download) (June 2024), [market design explainer](https://www.neso.energy/document/277671/download) or [Slow Reserve procurement rules](https://www.neso.energy/document/369921/download). **Found** rules are in none of them: they were inferred from published results, see [replication.md](replication.md#rules-found-in-the-data).

## Volumes

The accepted orders maximise welfare: what NESO's accepted bids are worth, minus what the accepted offers ask.

| Rule | Source |
|---|---|
| A parent order is accepted whole or not at all | documented |
| A child order is accepted for any share, only if its parent is accepted | documented |
| The shares of a basket's substitutable children add to at most 1 | documented |
| All products of an order share one ratio | documented |
| A unit has at most one accepted basket at any time, across services | documented |
| Looped baskets are accepted together or not at all | documented |
| A flexible group is accepted for one run of consecutive windows, at least its minimum long, with the same volume in each | documented |
| Baskets in a linked window are accepted in all of its windows or none | documented |
| Sales equal purchases for every product and window; every buy order can be cut | documented |
| A buy order without paradoxical acceptance never pays more than its price | documented |

## Prices

| Rule | Source |
|---|---|
| One price per product and window | documented |
| No accepted basket, loop or flexible group loses money in total | documented |
| No accepted child order loses money; in a flexible group, over its whole run | documented (clause 10.2.17 for the run) |
| Prices minimise procurement cost: accepted MW × price | documented |
| Windows in a linked window share one price | found |
| A flexible group's run gains nothing by dropping windows at either end, while the rest is still long enough | **found** |
| Among price sets of equal cost, the one with the least sum of squares | **found** |
| A product with nothing accepted is priced at 0 | found |
| Limits: Response −20 to 999.99, Quick and Slow Reserve 0 to 999.99, Balancing Reserve 0 to 10,000 | documented |

## Rounding

Prices round up to the next penny, also below zero. Child orders round to the nearest MW and substitutable children down. NESO's marginal buy orders absorb the difference.
