# Introduction to the market

Every day, the National Energy System Operator (NESO) buys the services that keep Great Britain's electricity system at 50 Hz the next day. It buys them in one auction, the Enduring Auction Capability (EAC), which this repo replicates. This page describes the market as of December 2026. Figures marked "measured" were computed from NESO's published orders and forecasts.

- [What is sold](#what-is-sold)
- [Who buys and who sells](#who-buys-and-who-sells)
- [When](#when)
- [What an offer looks like](#what-an-offer-looks-like)
- [What is known before the auction](#what-is-known-before-the-auction)
- [How prices form](#how-prices-form)
- [Sources](#sources)

## What is sold

Availability. A seller is paid to hold capacity ready, in £ per MW per hour, whether or not it is used. For the reserve services, the energy delivered when NESO calls on it is paid separately.

There are four services and twelve products, one for each direction. **Low** and **positive** products add power, or cut demand, when there is too little. **High** and **negative** products do the opposite.

| Service | Products | Purpose | Full delivery | Window | Traded here since |
|---|---|---|---|---|---|
| Dynamic Containment (DC) | DCL, DCH | catches the frequency after a sudden large loss | 1 second, automatic | 4 hours | November 2023 |
| Dynamic Moderation (DM) | DML, DMH | fast correction before the frequency leaves its normal range | 1 second, automatic | 4 hours | November 2023 |
| Dynamic Regulation (DR) | DRL, DRH | slower, continuous correction of small deviations | 10 seconds, automatic | 4 hours | November 2023 |
| Quick Reserve (QR) | PQR, NQR | restores the energy balance quickly | 1 minute from instruction | 30 minutes | December 2024 |
| Balancing Reserve (BR) | PBR, NBR | headroom and footroom for the control room | 10 minutes from instruction | 30 minutes | March 2024, in this auction since October 2025 |
| Slow Reserve (SR) | PSR, NSR | recovers the frequency after a loss, and replaced STOR | 15 minutes from instruction | 30 minutes, sold in runs of at least 2 hours | April 2026 |

DC, DM and DR together are called *Response*. The delivery day runs from 23:00 to 23:00, UK time. It has six Response windows, called EFA blocks, and 48 reserve windows.

For batteries, Response also asks for enough stored energy: 15 minutes of full delivery for DC, 30 for DM and 60 for DR.

**How much NESO buys** (measured, November and December 2026, orders above £0): 1,260 to 1,500 MW of each DC product, about 500 MW of each DM and DR product, 300 or 500 MW of PQR, 300 MW of NQR, 200 to 800 MW of PBR and 1,800 to 2,000 MW of PSR.

## Who buys and who sells

**One buyer: NESO.** Its needs come from the size of the largest possible loss, the inertia of the system, and demand and wind forecasts. Its orders say how many MW it wants at up to which price, for every product and window.

**Many sellers.** They are companies with batteries, gas engines, turbines or flexible demand, or aggregators acting for them. They offer through *units*. A unit is one site or a group of assets in the same area, tested and approved by NESO in advance (pre-qualified) through its Single Markets Platform.

| | Response | Quick Reserve | Balancing Reserve | Slow Reserve |
|---|---|---|---|---|
| Can sell | any approved unit | any approved unit | units in the Balancing Mechanism only | any approved unit |
| Smallest offer | 1 MW | 1 MW | 1 MW | 1 MW |
| Largest offer | 100 MW per product, by default | 300 MW | – | 300 MW, by default |

Measured in the auction for 15 December 2026: 35 companies offered 364 units, 171 of them in Response, 111 in Quick Reserve, 127 in Balancing Reserve and 193 in Slow Reserve. Many units offer in several services and can win only one at a time.

Batteries dominate. In the auction for 30 December 2026 they won 68% of the MW-hours sold. They supplied 99% of Response and 76% of Quick Reserve. Gas engines and gas turbines supplied most of Balancing Reserve and nearly all of Slow Reserve (measured).

## When

There is one auction a day, for the whole of the next delivery day. D is the day of delivery. All times are UK time.

| Time | What happens |
|---|---|
| D−15, 08:00 | The auction opens. Sellers can submit, change or cancel offers from now on |
| D−1, about 10:15 to 13:15 | NESO enters its buy orders (measured; it may do so until closing). Nobody else can see them |
| **D−1, 14:00** | **The auction closes.** From here, offers are binding and cannot be changed |
| D−1, about 14:30 | Results on the auction platform. The Response rules allow until 16:00 |
| D−1, about 14:45 to 15:00 | Results and every order, NESO's and the sellers', on the public data portal |
| D−1, 23:00 | Delivery starts |

In practice, sellers decide late. For the auction of 29 December 2026, 95% of the baskets carry an entry time after 08:00 that day, half of them after about 12:10, and the last one 13:55 (measured).

**Around the wholesale market.** The hourly day-ahead power auctions close earlier the same morning, at 09:20 (EPEX) and 09:50 (N2EX), so sellers know those prices when they bid here. The half-hourly power auction closes at 15:30, after the results here. A battery can therefore sell what it did not place.

**Earlier setups.** Until delivery on 29 October 2025, Balancing Reserve had its own auction at 08:15. Response moved to this auction in November 2023.

## What an offer looks like

A seller offers *baskets*. Each is for one unit, one service and one window, and contains:

- one **parent** order, taken whole or not at all
- up to 10 **child** orders, taken in part or in full, but only with their parent
- up to 10 **substitutable child** orders, which share the same capacity, so NESO takes a mix of at most 100%

An order can cover several products of the same service at once, such as DCL and DCH. A seller can offer several baskets for the same hours, and at most one is taken. Baskets in different windows can be tied together (*looped*), so that all are taken or none. In Slow Reserve, consecutive windows form a *flexible group* with a minimum run.

Response offers may be negative, down to −£20/MW/h: a battery may pay to provide DRH, probably because it is charged while doing so. Reserve offers start at £0.

The full rules are in [market-rules.md](market-rules.md), and the format in [protocol.md](protocol.md).

## What is known before the auction

Before 14:00 on D−1, a seller knows roughly **how much** NESO will buy, but not **what it will pay** or **what others offer**.

| Information | Known before closing? | Where |
|---|---|---|
| Volume NESO wants, by product and window | **Yes, almost exactly** (see below) | requirement forecasts on the data portal |
| Price limits of the auction, windows that are linked | Yes | notices to participants |
| NESO's bid prices | **No.** The rules keep its buy orders hidden until the results | – |
| Other sellers' offers | **No**, hidden until the results | – |
| Every order and result of past auctions, with company and unit names | Yes, up to the auction of the day before | [data portal](data.md) |
| Hourly day-ahead power prices for the delivery day | Yes, since that morning | power exchanges |
| Forecasts of demand, wind and solar | Yes | data portal |
| Half-hourly power auction, intraday prices, real frequency and calls on reserve | No, they come later | – |

### How good are the requirement forecasts?

Compared with NESO's actual buy orders above £0 (measured):

| Product | Forecast published | Difference from the actual orders | Checked on |
|---|---|---|---|
| DCL, DCH | 2 days before delivery | 6 to 7 MW on average, of about 1,410 MW | November and December 2026 |
| DML, DMH, DRL, DRH | no fixed schedule; the file of 22 December covers all of January | none | 23 to 30 December 2026 |
| PQR, NQR | monthly, for the whole next month | none | 23 to 30 December 2026 |
| PSR | monthly, for the whole next month | none | 23 to 30 December 2026 |
| PBR | about 2 weeks before, and again the day before the auction | none in 98% of windows | November and December 2026 |

Two more things that a seller can rely on:

- **NESO takes a little more for free.** On top of the requirement, it has an order at £0, of the same size in every window of November and December 2026: 100 MW for each DC product and PSR, 20 MW for each DM and DR product, 50 MW for each QR product and 200 MW for PBR.
- **The forecasts of NBR and NSR mislead.** They show a requirement of 1,450 MW and 1,800 MW, but NESO's buy orders for them were all at £0. Nothing can earn money there until that changes.

### What this means for this repo

The published auction files contain things that no seller could see: NESO's prices and the other offers of that day. Using them to *clear* a past auction is right. Using them to *choose* an offer for that auction is not, and makes any strategy look better than it is. A fair backtest builds its offer only from the "Yes" rows above.

## How prices form

All winners of a product and window get the same price, whatever they asked (*pay as clear*). NESO picks the set of offers worth most to it, and then the lowest prices at which no winner loses money. [formulation.md](formulation.md) has the details.

**Sellers usually set the price, not NESO.** In November and December 2026, NESO got everything it wanted above £0 in 75% to 99% of the windows, depending on the product (measured). Prices then follow the last offers needed, far below what NESO would have paid: for DCL, the median price was £2.00 and NESO's median top bid £90. Its bid prices matter in the other windows, where offers run short. Those are most frequent in Quick Reserve and DC.

**Services compete for the same units.** They clear together, so a high price in one draws units from the others. It also means that an offer in one market can move prices in all of them.

## Sources

NESO's documents:

- [Response procurement rules](https://www.neso.energy/document/378246/download): opening and closing times, hidden orders, binding offers, size limits
- [Slow Reserve procurement rules](https://www.neso.energy/document/369921/download) and [design proposal](https://www.neso.energy/document/366106/download)
- [Quick Reserve service summary](https://www.neso.energy/document/364336/download) and [Balancing Reserve guidance](https://www.neso.energy/document/303546/download)
- [Dynamic Response provider guidance](https://www.neso.energy/document/276606/download) and [technical requirements](https://www.neso.energy/industry-information/balancing-services/frequency-response-services/dynamic-services-dcdmdr)
- [Market design explainer](https://www.neso.energy/document/277671/download) and [EAC page](https://www.neso.energy/industry-information/balancing-services/enduring-auction-capability-eac)

Requirement forecasts on NESO's data portal:

- [DC, 4 days ahead](https://www.neso.energy/data-portal/dynamic-containment-4-day-forecast)
- [DM](https://www.neso.energy/data-portal/dynamic-moderation-requirements) and [DR](https://www.neso.energy/data-portal/dynamic-regulation-requirements)
- [Quick Reserve](https://www.neso.energy/data-portal/quick-reserve-auction-requirement-forecast), [Balancing Reserve](https://www.neso.energy/data-portal/balancing-reserve-auction-requirement-forecast) and [Slow Reserve](https://www.neso.energy/data-portal/slow-reserve-requirement-forecast)

Power exchange times: [Modo Energy](https://modoenergy.com/research/en/wholesale-trading-markets-explainer-gb-n2ex-epex-dayahead-intraday). Orders and results: [data.md](data.md).
