# NESO's data

From [EAC auction results](https://www.neso.energy/data-portal/eac-auction-results) and, for Balancing Reserve before 29 October 2025, [EAC-BR auction results](https://www.neso.energy/data-portal/eac-br-auction-results). `eac fetch` stores each auction as one compressed file under `data/` (or `EAC_DATA_DIR`). File ids are looked up each time, because NESO moves old auctions to archives.

| Market | From | To |
|---|---|---|
| Response | 3 November 2023 | today |
| Quick Reserve | 4 December 2024 | today |
| Balancing Reserve, own auction | 13 March 2024 | 29 October 2025 |
| Balancing Reserve, joint auction | 30 October 2025 | today |
| Slow Reserve | 1 April 2026 | today |

These are delivery days, read from the files in December 2026.

## What the columns really mean

- **A row of the sell table is one product of an order, not one order.** The order is (`basketID`, `productID`). `orderID` numbers the rows.
- **`loopedBasketID` names a loop, not a basket,** and is only unique within a unit.
- **`minimumConsecutiveWindows`** counts half hours.
- **Linked windows** are only in the results summary (`linkedServiceWindowID`), not with the buy orders. `joinedFamily` is empty.
- **An accepted order can show 0 MW** (`PARTIALLY_EXECUTED`): it rounded to zero, but can still set the price.
- In 2023 and early 2024, an accepted parent of 0 MW shows a ratio of 0, with status `EXECUTED`.
- Times are UTC.

## Gaps

- **26 to 31 October 2026:** no sell orders are published.
- **Missing loop ids.** Some baskets were accepted at a loss without a loop id, which the rules forbid. It is common from April to July 2026 (10 to 17 loops in most days checked) and rare otherwise. The converter restores the loop from baskets with consecutive ids and says so in `notes`. Loops whose baskets all earned cannot be noticed, so full clearings of those months have a little more freedom than NESO had.
- **July 2026** is stored as text. The downloader normalises it.
