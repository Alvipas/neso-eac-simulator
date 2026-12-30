# Simulating one offer fast

> **Status: proposal.** Nothing here is built yet. The figures come from a prototype outside the repo.

**Goal:** answer "what would this offer have won?" in under 30 seconds instead of about 5 minutes, with the same accepted volume.

**Idea:** one offer changes little of an auction. Start from the solution NESO published, let the solver reconsider only the offer and the rivals it could displace, and hold everything else.

## Why it is slow today

`simulate` clears the whole auction up to three times: without the offer, with it, and without it again to remove solver noise. Each run decides about 12,000 yes/no choices again and uses its full time limit. Yet the auction without the offer is already known: NESO published it.

Starting the current solver from a known solution does not help by itself. With a short time limit it searches everywhere at once, and may not reach the new offer: after 10 seconds it reported that a 50 MW battery sold nothing.

## Proposed strategy

| Step | What | When |
|---|---|---|
| 1. Prepare | Load the auction, build the volume model and take NESO's published yes/no choices as the start | once per auction |
| 2. Pick rivals | Find the baskets that the offer could displace, or that could come in with it | once per offer |
| 3. Solve twice | The volume problem **without** and **with** the offer, with only those baskets free | once per offer |
| 4. Price | The price problems for both solutions, as today | once per offer |
| 5. Grow | Double the number of rivals and repeat steps 3 and 4 until the result settles | until settled, or out of time |

The reported effect of the offer is the difference between the two solutions of step 3.

### Step 1: start from the published solution

Every published yes/no choice is held, and the solver sets the shares of child orders. This takes 0.2 seconds, and there is no baseline to compute.

Many choices are tied. A very small bonus for keeping what NESO chose (£0.002 per MW·h) breaks ties its way, so that what the offer does not touch does not move.

### Step 2: pick rivals by the size of the offer

Only baskets that sell the same products in the same windows compete directly. For each product window of the offer:

1. Rank NESO's **accepted** baskets by profit per MW·h at the published prices, lowest first. These are the first to lose their place.
2. Rank the **rejected** baskets by how far they were from earning, closest first. These could fill what is left.
3. Take baskets from each list until their volume is $c$ times that of the offer.
4. For each rejected basket taken, also free the accepted baskets of the same unit in the same hours.

Loops and flexible groups are freed whole. The prototype suggests starting at $c = 2$.

### Step 3: the restricted problem

It is [Problem 5](formulation.md#6-problem-5-restricted-volumes) with a different choice of what to hold. Let $\mathcal{J}^{\text{own}}$ be the yes/no choices of the offer and $\mathcal{J}^{\text{riv}}$ those of the rivals. All others keep their published value:

```math
\chi_j = \hat{\chi}_j \quad \forall j \notin \mathcal{J}^{\text{own}} \cup \mathcal{J}^{\text{riv}}
```

The run without the offer adds:

```math
\chi_j = 0 \quad \forall j \in \mathcal{J}^{\text{own}}
```

**Why the run without the offer is still needed.** Our solver finds small improvements to NESO's solution, worth £0 to £124 in the prototype at $c = 2$. Both runs have the same freedom, so these improvements cancel in the difference. Comparing with NESO's result directly would credit them to the offer.

### Step 5: when to stop

Stop when doubling the rivals leaves the accepted volume unchanged and moves revenue by less than 2%. If time runs out first, report the last result as not settled. This replaces the MIP gap as the stopping rule: a gap is measured against the welfare of the whole auction, millions of pounds, and says little about one offer.

## Evidence from the prototype

Four offers: 50 MW of DCL in one window; a 50 MW Slow Reserve block with a 4-hour minimum; a 40 MW peaker in Balancing Reserve, looped over half days; and a 50 MW battery in Response and Quick Reserve all day. "Full" is one complete clearing of 120 seconds with the offer in it.

| Day | Offer | Volume, fast ($c = 2$) | Volume, full | Revenue, fast | Revenue, full | Fast solve, both runs |
|---|---|---|---|---|---|---|
| 15 Dec 2026 | DCL | 200 MW·h | 200 | £400 | £414 | 0.4 s |
| | Slow Reserve | 1,100 | 1,100 | £1,068 | £1,382 | 18 s |
| | Peaker | 960 | 960 | £741 | £948 | 2 s |
| | Battery | 1,672 | 1,646 | £3,779 | £3,946 | 14 s |
| 20 Sep 2026 | DCL | 200 | 200 | £732 | £844 | 0.4 s |
| | Slow Reserve | 1,200 | 1,200 | £1,251 | £1,703 | 17 s, one run at its limit |
| | Peaker | 960 | 960 | £1,316 | £1,438 | 2 s |
| | Battery | 2,200 | 2,200 | £9,808 | £10,411 | 14 s |

Preparing the auction adds 6 to 8 seconds, once.

- **Volumes agree** in seven of eight cases, and within 2% in the other.
- **Rivals must be free.** With only the offer free, the solve takes 0.3 seconds, but blocks that have to push others out are wrong: the peaker sold nothing, and the Slow Reserve block 200 and 0 MW·h.
- **More rivals change little.** From $c = 2$ to $c = 4$, volumes stayed the same and revenue moved by less than 3%.
- **Revenue is lower in all eight cases,** by 3% to 27%. See the first open question.

## Plan

Each phase is one pull request.

1. **Honest solver status.** With a `gap` set, the engine reports `optimal` when it only reached the gap, and `simulate` then skips its noise correction. Add a separate status. *Done when* a test covers it and `protocol.md` says so.
2. **Validation set.** About 40 offers of different sizes, prices and services, on 10 days from every period of the market, with stored full results. Add **leave-one-out** cases: remove a unit that really took part, put its own offers back with the fast method, and compare with what NESO really gave it. *Done when* the set is frozen in `experiments/`.
3. **Prepared auction and restricted solve.** A reusable object for step 1, and an engine option to hold a given set of baskets. The engine stays free of files and dates. *Done when* holding nothing gives today's results.
4. **Rivals and stopping rule.** Steps 2 to 5, tuned on half of the validation set. *Done when* the other half meets the targets below.
5. **Command line.** `eac simulate` uses the fast method, and `--full` the current one. `eac sweep` prepares the auction once for all its prices. Docs updated.

**Targets on the unseen half:** volume within 5% of the full result in 90% of cases, revenue error understood and stated in the docs, and at most 30 seconds for the first offer and 15 for each further one on the same auction.

## Open questions

- **Which revenue is right?** The fast method keeps prices close to NESO's, while a full clearing drifts to another of many near-equal solutions with other prices. But eight out of eight on the same side suggests a bias in one of the two. Leave-one-out cases can settle it, because there the true answer is published.
- **Auctions whose published result breaks our rules.** Some loop ids are missing from NESO's files, and one auction has a unit with two baskets at once ([replication.md](replication.md#open-questions)). The start must then free the baskets concerned instead of holding them.
- **Large offers.** One that displaces hundreds of MW may change the whole auction. It would show as a result that does not settle, and the tool should then suggest `--full`.
- **Limits that stay.** Rivals and NESO's bids do not react to the offer, and NESO's own search might have landed on another solution with it.
