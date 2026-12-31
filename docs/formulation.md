# Mathematical formulation

The programs that `clear(request, options)` and the quick simulation solve, and the heuristics around them. It describes the code in [`volumes.py`](../src/eac/engine/volumes.py), [`prices.py`](../src/eac/engine/prices.py), [`result.py`](../src/eac/engine/result.py), [`clear.py`](../src/eac/engine/clear.py), [`local.py`](../src/eac/engine/local.py) and [`heuristic.py`](../src/eac/engine/heuristic.py). Where each rule comes from is in [market-rules.md](market-rules.md).

- [Solution strategy](#solution-strategy)
- [Where the problems come from](#where-the-problems-come-from)

1. [Nomenclature](#1-nomenclature)
2. [Problem 1: volumes (mixed-integer linear program)](#2-problem-1-volumes)
3. [Problem 2: prices (linear program)](#3-problem-2-prices)
4. [Problem 3: ties between prices (quadratic program)](#4-problem-3-ties-between-prices)
5. [Problem 4: volumes with price cuts (mixed-integer linear program)](#5-problem-4-volumes-with-price-cuts)
6. [Problem 5: restricted volumes (mixed-integer linear program)](#6-problem-5-restricted-volumes)
7. [Heuristics](#7-heuristics)
8. [Rounding](#8-rounding)

## Solution strategy

Volumes first, then prices, then rounding. Most of the time goes to the volumes; prices take about 0.1 seconds. $T$ is the time limit, 120 seconds by default.

| Step | What is solved | When | Time |
|---|---|---|---|
| 1 | Problem 5: a first set of accepted orders, by [rounding the relaxation](#71-first-solution-rounding-the-relaxation) of Problem 1 | always, or [from a known solution](#74-starting-from-a-known-solution) if one is given | up to $0.15 T$ |
| 2 | Problem 1: the [whole volume problem](#72-whole-problem), starting from step 1 | always; small auctions are proven optimal here | up to $0.3 T$ |
| 3 | Problem 5, many times: [one stretch of the day after another](#73-improvement-by-stretches-of-the-day) | only if step 2 did not prove the optimum | until $T$ |
| 4 | Problem 2: the cheapest prices for the accepted orders | once volumes are final | under a second |
| 5 | Problem 3: the flattest of the equally cheap prices | always, right after step 4 | under a second |
| 6 | Problem 4: volumes again, with the conflict [ruled out](#76-price-cuts), by steps 1 to 3; then steps 4 and 5 | only if step 4 had to break a buyer's limit; at most 20 rounds | up to $T / 4$ a round |
| 7 | [Rounding](#8-rounding) and rejection codes | always, at the end | under a second |

The [quick simulation](#75-one-change-to-a-known-auction) of an offer replaces steps 1 to 3 with a few runs of Problem 5 that start from NESO's published result. Steps 4, 5 and 7 are the same. The optional [heuristic method](#77-search-and-combination) replaces them with a local search and one run of Problem 5.

So a normal clearing solves Problems 1, 2 and 3 once each, with Problem 5 as the tool that makes Problem 1 fast enough. No real auction tested has needed Problem 4.

## Where the problems come from

NESO publishes its method in words, not as equations. Its [algorithm description](https://www.neso.energy/document/282401/download) (N-SIDE, June 2024) and [Slow Reserve procurement rules](https://www.neso.energy/document/369921/download) state the objectives, the rules and the order of the steps. **All the equations here are our own writing of those rules.** Two things go further: where NESO's documents are silent we inferred a rule from its published results, and where its solver is a black box we built our own search.

| Problem | What it decides | Source |
|---|---|---|
| 1. Volumes | which orders are accepted | **NESO's method.** Objective and rules are documented; the choice of variables is ours |
| 2. Prices | the cheapest valid prices | **NESO's method,** plus one rule we inferred (the ends of a run) |
| 3. Ties between prices | which of the equally cheap price sets | **Our interpretation,** inferred from published prices |
| 4. Price cuts | what to do if a buyer's limit cannot be met | **Our own.** The rule is NESO's, the way to enforce it is ours |
| 5. Restricted volumes, and the heuristics | nothing new: a way to solve Problem 1 in time | **Our own.** NESO names no heuristic |

### Why each problem is defined this way

**Problem 1: volumes first, without prices.** This split is NESO's. Its algorithm fixes the accepted orders by maximising welfare, as a mixed-integer linear program, and sets prices afterwards. It works because sell orders may be rejected even if they would have earned, and most buy orders may pay more than their price, so almost any set of accepted orders has valid prices. The one difference is when prices are computed: NESO's description solves the price problem for every whole solution its search finds, and we solve it once, for the final one. Our choice of variables, one switch for all baskets that stand or fall together, keeps the program small.

**Problem 2: cheapest prices.** NESO documents the objective, which is to minimise procurement cost, and the rule that no accepted seller loses money. We added three things:

- *The ends of a run* (set 4 of $\mathcal{L}$). NESO only asks that a flexible group does not lose money in total. With that rule alone, our Slow Reserve prices came out different from the published ones. The published prices never let a group gain by dropping windows at either end, in about 5,500 cases checked, so we made it a constraint.
- *One price for a linked window.* The documents link the accepted shares, not the prices, but the published prices are always equal.
- *The penalty on a buyer's limit.* It keeps the program solvable when a limit cannot be met, and shows which one is in the way. Problem 4 then deals with it.

**Problem 3: the flattest prices.** NESO says that minimising cost can leave several valid price sets, and does not say how it picks one. Its published prices do: where our cheapest prices were 5.67, 4.00, 4.00, 4.00 and 4.00, NESO's were 4.34 in all five windows, at the same cost. The least sum of squares reproduces that pattern, and with it 99.3% of prices match on 38 auctions that were not used to find it. It is a separate problem, solved after Problem 2, so that flatter prices can never raise the cost. NESO may use another method that gives the same prices.

**Problem 4: price cuts.** The rules say that some buy orders must never pay more than their price, but not how the algorithm makes sure of it. Putting prices inside Problem 1 would multiply prices by volumes, and the program would no longer be linear. Ruling out one bad combination at a time keeps it linear, and costs nothing when there is no conflict. No real auction tested has needed it.

**Problem 5 and the heuristics.** NESO's solver keeps the best solution found within a time limit that it does not publish. Ours has to run in about two minutes with a free solver, which cannot prove the best solution of a 2026 auction in that time. Re-solving a few hours at a time works well because most orders only touch nearby windows. The steps are 4 hours because that is the length of a Response window. The heuristics never change the rules: every solution they find is valid for Problem 1, and the bound says how far from the best it can be.

### What this means for the results

Problems 1 and 2 decide what is a valid result, so an error there would be an error in the rules. Problem 3 only picks between prices of equal cost. The heuristics decide which of many almost equal solutions is found, and so does NESO's own search, which is the main reason why single prices differ from the published ones in large auctions. The evidence is in [replication.md](replication.md), and the source of every single rule in [market-rules.md](market-rules.md).

## 1. Nomenclature

Symbols used by more than one problem. Each problem then lists what it uses and adds its own.

**Constraint numbers** stand in the text above each formula, because GitHub does not draw them inside it.

**Conventions.** Sets are calligraphic or Greek capitals (GitHub may draw the calligraphic ones as plain capitals; no other symbol uses those letters), parameters are Roman or Greek letters defined as data, and variables are $w, x, y, r, s, z, \theta, \lambda, \varepsilon$. A bar, as in $\bar{y}$, is a value found by an earlier problem. Volumes are in MW, prices in £/MW/h, windows in hours and money in £.

### Sets and indices

| Symbol | Meaning |
|---|---|
| $p$ | product (DCL, DCH, DML, DMH, DRL, DRH, PQR, NQR, PBR, NBR, PSR, NSR) |
| $k = (p, t) \in \mathcal{K}$ | product window: product $p$ in the window that starts at $t$ |
| $\pi \in \Pi$ | price zone: one product window, or all the product windows of a linked window |
| $\pi(k), \pi(b)$ | price zone of product window $k$, or of the product window of buy order $b$ |
| $i \in \mathcal{B}$ | basket; $u(i)$ is its unit and $t(i)$ the start of its window |
| $n$ | order within a basket; $n = 0$ is the parent |
| $f \in \mathcal{F}$ | family: what is tied together, that is a single basket, a loop, or a flexible group (which may also be looped) |
| $g \in \mathcal{G}$ | flexible group; $\mathcal{G}_f$ are those of family $f$ |
| $e \in \mathcal{E}$ | block: baskets that are switched on by the same decision (see below) |
| $e(i)$ | block of basket $i$ |
| $f(e)$ | family of block $e$ |
| $\mathcal{N}_e^{C}, \mathcal{N}_e^{S}$ | child orders and substitutable child orders of block $e$ |
| $b \in \mathcal{D}$ | buy order; $k(b)$ is its product window |

**Blocks.** A flexible group that can only be taken whole, because its minimum run is all its windows, is one block. Any other flexible group has one block per window, except that the windows of a linked window form one block together. Every basket outside a flexible group is a block of its own. All baskets of a block have the same orders, so order $n$ of a block means order $n$ of each of its baskets.

$\mathcal{E}_g^{F}$ are the blocks of a flexible group $g$ that is not taken whole, in time order, and $\mathcal{E}^{F}$ is the union over all such groups. $\mathcal{E}^{W}$ are the other blocks.

### Parameters

| Symbol | Unit | Meaning |
|---|---|---|
| $h_i, h_k, h_b$ | h | length of the window of basket $i$, product window $k$ or buy order $b$ |
| $a_{inp}$ | MW | volume of product $p$ in order $n$ of basket $i$ |
| $c_{inp}$ | £/MW/h | price asked for it |
| $d_b$ | MW | volume of buy order $b$ |
| $v_b$ | £/MW/h | price of buy order $b$ |
| $m_g$ | windows | minimum run of flexible group $g$. At most its number of windows: a shorter group is refused |
| $\lambda_{\pi}^{\min}, \lambda_{\pi}^{\max}$ | £/MW/h | price limits |
| $T$ | s | time limit (`time_limit`, 120) |

The amount asked for order $n$ of a whole block is

```math
C_{en} = \sum_{i \in e} h_i \sum_{p} a_{inp} \, c_{inp}
```

## 2. Problem 1: volumes

Chooses the accepted orders. Prices do not appear: see [why two programs are enough](engine.md#why-two-programs-are-enough).

### Sets

$\mathcal{K}$, $\mathcal{B}$, $\mathcal{F}$, $\mathcal{G}$, $\mathcal{E}$, $\mathcal{E}^{W}$, $\mathcal{E}_g^{F}$, $\mathcal{N}_e^{C}$, $\mathcal{N}_e^{S}$ and $\mathcal{D}$ from the nomenclature, and:

| Symbol | Meaning |
|---|---|
| $\mathcal{B}_k$ | baskets whose window starts at $t$, for $k = (p, t)$ |
| $\mathcal{D}_k$ | buy orders for product window $k$ |
| $\Phi$ | substitutable buy families; $\mathcal{D}_{\phi}$ are the buy orders of family $\phi \in \Phi$ |
| $\Psi$ | joined buy families; $\mathcal{D}_{\psi}$ are the buy orders of family $\psi \in \Psi$ |
| $\Omega_{u\tau}$ | distinct switches $X_e$ (defined below) of the baskets of unit $u$ whose window covers half hour $\tau$ |
| $\mathcal{E}^{0}$ | blocks that cover a linked window only in part |

### Parameters

$h$, $a$, $C$, $d$, $v$ and $m$ from the nomenclature. $\lvert e \rvert$ is the number of windows in block $e$.

### Variables

| Symbol | Domain | Meaning |
|---|---|---|
| $w_f$ | $0$ or $1$ | family $f$ is accepted |
| $x_e$ | $0$ or $1$ | block $e \in \mathcal{E}^{F}$ of a flexible group is accepted |
| $s_e$ | $[0, 1]$ | the group's run starts at block $e \in \mathcal{E}^{F}$ |
| $y_{en}$ | $[0, 1]$ | accepted share of child order $n$ of block $e$ |
| $r_{gn}$ | $[0, 1]$ | share of child order $n$ common to the whole run of group $g$ |
| $z_b$ | $[0, 1]$ | accepted share of buy order $b$ |

The switch $X_e$ of a block is short for one of the two binary variables:

- $X_e = w_{f(e)}$ for the blocks in $\mathcal{E}^{W}$
- $X_e = x_e$ for the blocks in $\mathcal{E}^{F}$

The parent order is accepted when the switch is 1.

So all the baskets of a loop share the variable $w_f$, which is what makes the loop all or nothing.

### Objective function

Maximise welfare, the value of accepted buy orders minus the amount asked by accepted sell orders:

```math
\max \; W = W^{\text{buy}} - W^{\text{sell}}
```

```math
W^{\text{buy}} = \sum_{b \in \mathcal{D}} h_b \, d_b \, v_b \, z_b
```

```math
W^{\text{sell}} = \sum_{e \in \mathcal{E}} \Big( C_{e0} \, X_e + \sum_{n \ge 1} C_{en} \, y_{en} \Big)
```

### Constraints

**(1.1) Balance.** Sales equal purchases in every product window $k = (p, t)$. With accepted sales

```math
S_k = \sum_{i \in \mathcal{B}_k} \Big( a_{i0p} \, X_{e(i)} + \sum_{n \ge 1} a_{inp} \, y_{e(i)n} \Big)
```

the constraint is

```math
S_k = \sum_{b \in \mathcal{D}_k} d_b \, z_b \quad \forall k \in \mathcal{K}
```

**(1.2) Child orders** need their parent:

```math
y_{en} \le X_e \quad \forall e \in \mathcal{E}, \; n \in \mathcal{N}_e^{C}
```

**(1.3) Substitutable child orders** share the capacity that their parent opens:

```math
\sum_{n \in \mathcal{N}_e^{S}} y_{en} \le X_e \quad \forall e \in \mathcal{E}
```

**(1.4) One basket at a time** for each unit, across services. A loop counts once in each half hour:

```math
\sum_{X \in \Omega_{u\tau}} X \le 1 \quad \forall u, \tau
```

**Flexible groups,** (1.5) to (1.8), run once, for at least their minimum. They hold for every group $g$ that is not taken whole, and $f$ is its family.

**(1.5)** Windows are only accepted if the group is:

```math
x_e \le w_f \quad \forall g, \; e \in \mathcal{E}_g^{F}
```

**(1.6)** A run starts where a block is accepted and the block before it, $e^{-}$, is not. For the first block, $x_{e^{-}} = 0$:

```math
x_e - x_{e^{-}} \le s_e \quad \forall g, \; e \in \mathcal{E}_g^{F}
```

**(1.7)** There is at most one run:

```math
\sum_{e \in \mathcal{E}_g^{F}} s_e \le w_f \quad \forall g
```

**(1.8)** It has at least the minimum number of windows. A run that starts at most once has no gaps, so its total length is enough:

```math
\sum_{e \in \mathcal{E}_g^{F}} \lvert e \rvert \, x_e \ge m_g \, w_f \quad \forall g
```

**(1.9) Same volume in every window of a run.** For every such group $g$, and each of its blocks $e$ and child orders $n$, the share equals $r_{gn}$ where the block is accepted. Elsewhere it is zero, by (1.2) and (1.3):

```math
y_{en} \le r_{gn}
```

```math
y_{en} \ge r_{gn} + x_e - 1
```

**(1.10) Substitutable buy orders.** The shares of a family add to at most 1:

```math
\sum_{b \in \mathcal{D}_{\phi}} z_b \le 1 \quad \forall \phi \in \Phi
```

**(1.11) Joined buy orders.** A family has a single share:

```math
z_b = z_{b'} \quad \forall \psi \in \Psi, \; b, b' \in \mathcal{D}_{\psi}
```

**(1.12) Linked windows** covered in part cannot be delivered:

```math
X_e = 0 \quad \forall e \in \mathcal{E}^{0}
```

**(1.13) Domains:**

```math
w_f, \, x_e \in \lbrace 0, 1 \rbrace
```

```math
s_e, \, y_{en}, \, r_{gn}, \, z_b \in [0, 1]
```

The code has no rows for (1.11) and (1.12): a joined family is one column, and a blocked switch has an upper bound of 0.

### Screening

Child orders that can never add welfare are left out before solving. With $\hat{v}_{p,t}$ the highest buy price in product window $(p, t)$ (0 if none is positive), child order $n$ is dropped from block $e \in \mathcal{E}^{W}$ when

```math
C_{en} > \sum_{i \in e} h_i \sum_{p} a_{inp} \, \hat{v}_{p, t(i)}
```

and from a flexible group when this holds in each of its windows. This is exact, not a heuristic: buy orders can be cut to any share, so rejecting such an order and cutting purchases by the same volume never lowers welfare. The exceptions are joined buy families, whose shares cannot be cut one window at a time. NESO's data has none.

## 3. Problem 2: prices

Finds the cheapest prices at which no accepted seller loses money, with the volumes of Problem 1 fixed.

### Sets

$\Pi$, $\mathcal{B}$, $\mathcal{F}$, $\mathcal{G}$ and $\mathcal{D}$ from the nomenclature, and:

| Symbol | Meaning |
|---|---|
| $\mathcal{L}$ | sets of accepted basket orders $(i, n)$ that must not lose money together |
| $\Pi^{+}, \Pi^{0}$ | price zones where something clears, $V_{\pi} > 0$, and where nothing does |
| $\mathcal{D}^{\text{cap}}$ | accepted buy orders without paradoxical acceptance and with $v_b < \lambda_{\pi(b)}^{\max}$ |

$\mathcal{L}$ holds one set $\ell$ for each of these:

1. **Family:** all accepted orders of a family. The surplus of a loop is pooled.
2. **Child order:** each accepted child outside a flexible group, alone.
3. **Child order over a run:** each accepted child of a flexible group, over all the windows of the run.
4. **Ends of a run:** let the accepted blocks of group $g$ be $e_1, \dots, e_R$ in time order. All accepted orders of the first $j$ blocks form a set, for every $j < R$ that leaves a long enough run:

```math
\sum_{q = j+1}^{R} \lvert e_q \rvert \ge m_g
```

   and so do all accepted orders of the last $j$ blocks, for every $j < R$ with

```math
\sum_{q = 1}^{R-j} \lvert e_q \rvert \ge m_g
```

Set 4 is not in NESO's documents. It was [found in its prices](replication.md#rules-found-in-the-data).

### Parameters

| Symbol | Unit | Meaning |
|---|---|---|
| $\bar\rho_{in}$ | – | accepted share of order $n$ of basket $i$: $\bar X_{e(i)}$ for the parent, $\bar y_{e(i)n}$ for a child |
| $\Lambda_{ip\pi}$ | 0 or 1 | 1 if product $p$ in the window of basket $i$ belongs to price zone $\pi$ |
| $Q_{\ell\pi}$ | MW·h | accepted volume of set $\ell$ in price zone $\pi$ |
| $A_{\ell}$ | £ | amount asked by set $\ell$ |
| $V_{\pi}$ | MW·h | accepted volume in price zone $\pi$, rounded to 0.01 |
| $\lambda_{\pi}^{\min}, \lambda_{\pi}^{\max}$ | £/MW/h | price limits |
| $\kappa_b$ | £/MW/h | highest price that buy order $b$ may pay: the larger of $v_b$ and $\lambda_{\pi(b)}^{\min}$ |
| $M$ | – | penalty factor, $10^4$ |
| $\delta$ | – | small weight, $10^{-3}$ |

```math
Q_{\ell\pi} = \sum_{(i,n) \in \ell} \sum_{p} \Lambda_{ip\pi} \, h_i \, a_{inp} \, \bar\rho_{in}
```

```math
A_{\ell} = \sum_{(i,n) \in \ell} \sum_{p} h_i \, a_{inp} \, c_{inp} \, \bar\rho_{in}
```

```math
V_{\pi} = \sum_{i \in \mathcal{B}} \sum_{n} \sum_{p} \Lambda_{ip\pi} \, h_i \, a_{inp} \, \bar\rho_{in}
```

### Variables

| Symbol | Domain | Meaning |
|---|---|---|
| $\lambda_{\pi}$ | within limits | clearing price of price zone $\pi$ |
| $\varepsilon_b$ | $\ge 0$ | how far the price exceeds the limit of buy order $b \in \mathcal{D}^{\text{cap}}$ |

### Objective function

Minimise procurement cost $P$. The other terms price the zones where nothing clears as near zero as possible, and allow a buyer's limit to be broken only when nothing else works:

```math
\min \; P + \delta \, P^{0} + M \, P^{\text{cap}}
```

```math
P = \sum_{\pi \in \Pi^{+}} V_{\pi} \, \lambda_{\pi}
```

```math
P^{0} = \sum_{\pi \in \Pi^{0}} \lambda_{\pi}
```

```math
P^{\text{cap}} = \sum_{b \in \mathcal{D}^{\text{cap}}} ( V_{\pi(b)} + 1 ) \, \varepsilon_b
```

### Constraints

**(2.1) No accepted seller loses money:**

```math
\sum_{\pi \in \Pi} Q_{\ell\pi} \, \lambda_{\pi} \ge A_{\ell} \quad \forall \ell \in \mathcal{L}
```

**(2.2) Buyers that may not lose money:**

```math
\lambda_{\pi(b)} - \varepsilon_b \le \kappa_b \quad \forall b \in \mathcal{D}^{\text{cap}}
```

**(2.3) Price limits.** Zones where nothing clears are not priced below zero:

```math
\lambda_{\pi}^{\min} \le \lambda_{\pi} \le \lambda_{\pi}^{\max} \quad \forall \pi \in \Pi^{+}
```

```math
\max(\lambda_{\pi}^{\min}, 0) \le \lambda_{\pi} \le \lambda_{\pi}^{\max} \quad \forall \pi \in \Pi^{0}
```

**(2.4) Domains:**

```math
\varepsilon_b \ge 0 \quad \forall b \in \mathcal{D}^{\text{cap}}
```

The code divides each row of (2.1) by its largest $Q_{\ell\pi}$, for numerical stability.

## 4. Problem 3: ties between prices

Problem 2 often has many solutions of equal cost. NESO publishes the flattest one ([found in its prices](replication.md#rules-found-in-the-data)).

### Sets

$\Pi$ and $\mathcal{L}$ as in Problem 2, and the constraints that hold with equality in every solution of minimum cost. They are read from the shadow prices of Problem 2, with a tolerance of $10^{-5}$:

| Symbol | Meaning |
|---|---|
| $\mathcal{L}^{*}$ | rows of (2.1) with a shadow price other than zero |
| $\mathcal{D}^{*}$ | rows of (2.2) with a shadow price other than zero |
| $\Pi^{*}$ | price zones whose price has a reduced cost other than zero |

### Parameters

$Q$, $A$, $\kappa$ and the price limits of Problem 2, and its solution $\bar{\lambda}$, $\bar{\varepsilon}$.

### Variables

$\lambda_{\pi}$, the final clearing prices.

### Objective function

```math
\min \; \sum_{\pi \in \Pi} \lambda_{\pi}^{2}
```

A linked window counts once, whatever its length.

### Constraints

Those of Problem 2, (2.1) to (2.3), with $\varepsilon_b = \bar{\varepsilon}_b$, and:

**(3.1)** Sellers that exactly break even still do:

```math
\sum_{\pi \in \Pi} Q_{\ell\pi} \, \lambda_{\pi} = A_{\ell} \quad \forall \ell \in \mathcal{L}^{*}
```

**(3.2)** Buyers' limits that hold the price still do:

```math
\lambda_{\pi(b)} = \kappa_b + \bar{\varepsilon}_b \quad \forall b \in \mathcal{D}^{*}
```

**(3.3)** Prices held at a limit stay there:

```math
\lambda_{\pi} = \bar{\lambda}_{\pi} \quad \forall \pi \in \Pi^{*}
```

By complementary slackness, (3.1) to (3.3) describe exactly the prices of minimum cost, without a constraint on the cost itself, which is badly scaled. If the quadratic program fails, the prices of Problem 2 are kept.

## 5. Problem 4: volumes with price cuts

Solved only when Problem 2 has to break the limit of a buy order that may not lose money, by more than £0.005. It is Problem 1 plus one cut for each conflict found so far.

### Sets

Those of Problem 1, and:

| Symbol | Meaning |
|---|---|
| $\Gamma$ | conflicts found so far |
| $b_c$ | buy order whose limit was broken in conflict $c$ |
| $\Omega_c$ | distinct accepted switches $X_e$ that pushed the price up in conflict $c$ (see [heuristic 5](#75-price-cuts)) |

### Parameters

Those of Problem 1.

### Variables

Those of Problem 1, and $\theta_c \in \lbrace 0, 1 \rbrace$: buy order $b_c$ is accepted, in any share.

### Objective function

That of Problem 1.

### Constraints

(1.1) to (1.13), and:

**(4.1)** $\theta_c$ is 1 if the buy order is accepted at all:

```math
z_{b_c} \le \theta_c \quad \forall c \in \Gamma
```

**(4.2)** Not everything in the conflict can be accepted together:

```math
\sum_{X \in \Omega_c} X + \theta_c \le \lvert \Omega_c \rvert \quad \forall c \in \Gamma
```

## 6. Problem 5: restricted volumes

Problem 1 or 4 with some yes/no choices held. The heuristics solve it many times, with different choices held.

### Sets

Those of the full problem, and:

| Symbol | Meaning |
|---|---|
| $\mathcal{J}$ | all binary variables $\chi_j$: $w_f$, $x_e$ and $\theta_c$ |
| $\mathcal{J}^{\text{hold}} \subseteq \mathcal{J}$ | those that are held |

### Parameters

Those of the full problem, and $\hat{\chi}_j \in \lbrace 0, 1 \rbrace$, the value at which $\chi_j$ is held.

### Variables

Those of the full problem. All continuous variables stay free.

### Objective function

That of Problem 1.

### Constraints

Those of the full problem, and:

**(5.1)** Held choices keep their value:

```math
\chi_j = \hat{\chi}_j \quad \forall j \in \mathcal{J}^{\text{hold}}
```

Every solution is valid for the full problem, so its welfare is a lower bound. The upper bound always comes from the full problem.

## 7. Heuristics

An auction from 2026 has about 12,000 binary variables, and HiGHS does not prove the optimum of Problem 1 in two minutes. The heuristics find good volumes in that time. Problems 2 and 3 are solved exactly, in about 0.1 seconds.

The order is: 7.1, 7.2, 7.3 until the time is up, then Problems 2 and 3. If a buyer's limit is broken, 7.6 and again from 7.1. The quick simulation follows 7.5 instead, and the heuristic method 7.7.

It stops early when the full problem is solved, or when the bound $\overline{W}$ and the welfare $W$ of the best solution meet:

```math
\overline{W} - W \le \max \big( 10^{-4}, \; \gamma \lvert W \rvert \big)
```

where $\gamma$ is the option `gap` (0 by default). The response reports $(\overline{W} - W) / \max(1, \lvert W \rvert)$.

### 7.1 First solution: rounding the relaxation

1. Solve the relaxation of the problem, with every $\chi_j \in [0, 1]$. Call its solution $\tilde{\chi}$.
2. Solve Problem 5 for at most $0.15 T$, holding the choices that the relaxation has already settled:
   - $\hat{\chi}_j = 0$ if $\tilde{\chi}_j < 10^{-6}$
   - $\hat{\chi}_j = 1$ if $\tilde{\chi}_j > 1 - 10^{-6}$

The others are free. If no solution is found, start from rejecting everything.

### 7.2 Whole problem

Solve the full problem from that solution, for at most $\max(0.3 T, 1)$ seconds. Small auctions finish here, with a proof of optimality. For the others this gives the bound $\overline{W}$, and often a better solution.

### 7.3 Improvement by stretches of the day

Re-solve one stretch of the day at a time and hold the rest of the best solution $\chi^{\text{best}}$. Time is in hours from the start of the day, and $H$ is its length.

For each width $\omega$ = 4, 8, 12 and 16 hours:

1. Take the stretches $[\ell, \ell + \omega)$ with $\ell = 0, 4, 8, \dots$ in turn, from the first to the last and round again. There are

```math
\max \Big( 1, \; \Big\lceil \frac{H - \omega}{4} \Big\rceil + 1 \Big)
```

2. A binary variable is free if its baskets overlap the stretch. With $\alpha_j$ the start of its first half hour and $\beta_j$ the start of its last one, this is $\alpha_j < \ell + \omega$ and $\beta_j \ge \ell$. All others are held at $\chi^{\text{best}}_j$. The variables $\theta_c$, and $w_f$ of a flexible group not taken whole, are always free.
3. Solve Problem 5 from the best solution, for at most $2.5 \omega$ seconds or the time left.
4. Keep the result if it improves welfare by more than £0.001.
5. Go to the next width after a full round without improvement.

A loop that spans the day overlaps every stretch, so it is never held.

### 7.4 Starting from a known solution

`clear` accepts a known solution, `start`, which replaces 7.1. It solves Problem 5 with every binary variable held at the value that the solution gives it. That leaves a linear program in the shares.

What-if runs use it so that solver noise does not look like an effect of the offers:

1. Clear the auction as it was. The result is $R_0$.
2. Clear the changed auction, starting from $R_0$. The result is $R_1$.
3. Unless both are proven optimal, clear the auction as it was again, starting from $R_1$, with limit $T / 2$. If its welfare is above that of $R_0$, it replaces $R_0$.
4. Compare $R_1$ with $R_0$.

### 7.5 One change to a known auction

The quick simulation (`quick.simulate`) knows the result of the auction without the offer: NESO published it. It never solves Problem 1 whole. Let $\mathcal{J}^{\text{own}}$ be the binary variables of the offer's baskets, and $T$ the time limit, 25 seconds by default.

**Known solution.** Hold every $\chi_j$ at the published choice, with $\chi_j = 0$ for the offer, and solve for the shares. A choice that breaks a constraint of Problem 1 is left free.

**Ties.** While searching, keeping a published choice is worth £0.002 per MW·h. It decides nothing but ties, and reported welfare does not include it.

**Cost of changing a choice.** Solve the relaxation of Problem 1, with every $\chi_j \in [0, 1]$. It takes under a second, and gives the value $\tilde{\chi}_j$ and the reduced cost $\rho_j$ of each choice. Forcing $\chi_j$ away from $\tilde{\chi}_j$ costs at least $\lvert \rho_j \rvert$ of the relaxation's welfare, which is also the bound $\overline{W}$.

**One improvement** of the best solution $\chi^{\text{best}}$ with $n$ free choices:

1. Rank the choices. First those where the relaxation disagrees with the best solution, and then by $\lvert \rho_j \rvert$, smallest first.
2. Solve Problem 5 with $\mathcal{J}^{\text{own}}$ and the first $n$ free, and the rest held at $\chi^{\text{best}}_j$.
3. Keep the result if it is better.

A phase of length $\tau$ makes these improvements in turn:

| Free choices | Taken from | At most |
|---|---|---|
| 400 | the whole day | $0.2 \tau$ |
| 1,000 | the whole day | $0.5 \tau$ |
| 1,000 each | stretches of 8 hours that touch the offer, one every 4 hours | $0.15 \tau$ each, until $\tau$ |

**The simulation** has three phases:

1. Without the offer, from the known solution, for $0.2 T$. The result is $R_0$.
2. With the offer free, from $R_0$, for $0.65 T$. The result is $R_1$.
3. Without the offer again, from the choices of $R_1$, for $0.15 T$. If it is better than $R_0$, it replaces it.

Then Problems 2 and 3 give the prices of both, and the report compares $R_1$ with $R_0$. A unit that is taken out works the same way, with its variables held at 0 in phase 2.

### 7.6 Price cuts

When $\varepsilon_b > 0.005$ for some $b \in \mathcal{D}^{\text{cap}}$, find the baskets that forced the price. Start from the price zone $\pi(b)$. Take every row of (2.1) with a shadow price other than zero that shares a price zone with those reached so far, add the zones and the family of that row, and repeat until nothing is added. The accepted switches of those families are $\Omega_c$.

Add the cut, solve Problem 4 with limit $\max(T / 4, 1)$, and solve Problems 2 and 3 again. Repeat until no limit is broken, or for `max_price_cuts` rounds (20). If a limit is still broken then, the response says so in `notes`.

This is a repair and not exact. A cut also rules out combinations with the same baskets but other child shares, which might have had valid prices, and the bound then refers to the problem with the cuts. No real auction tested has needed it.

### 7.7 Search and combination

The heuristic method (`heuristic.clear` and `simulate.heuristic`) replaces steps 1 to 3 of the solution strategy. It uses the structure of the auction: buy orders are not linked to each other, so units only interact through the volume of each product and window.

**Welfare of a window.** Let $F_{p,t}$ be the MW sold in window $t$ of product $p$ by parents and by children tied to other windows or products. The other children are in merit order: each has a price and a size, and any part of it can be taken. For given $F_{p,t}$, the best welfare $V_{p,t}(F_{p,t})$ comes from meeting NESO's bids, dearest first, with the fixed volume and then with those children, cheapest first. It is concave and piecewise linear, so its slope is a list of steps. Total welfare is

```math
W = \sum_{p,t} V_{p,t}(F_{p,t}) - \sum_{f \text{ taken}} C_f
```

where $C_f$ is the cost of the parents and tied children of family $f$. A move changes a few $F_{p,t}$, so its effect is read from the steps. Above the sum of NESO's bids, each MW costs £1,000,000, which no solution can afford.

**The best answer of a unit.** With all other units held, the gain $g_f$ of each of its families follows from the steps. The share of a tied child is found by halving, as the gain is concave in it, and for a flexible group the best run by trying all runs. The unit then takes the set of families that do not overlap with the largest sum of gains. If each covers its hours without a gap, going once through the day finds it; those with gaps are tried in or out one by one.

**Going price.** $\pi_{p,t}$ is the price asked by the dearest 4% of the MW accepted in the window. The margin $m_f$ of a family is its gain at these prices. Its net margin subtracts the margins of the families it would push out in the same unit, and for an accepted family it is negative if another offer of the unit would earn more. Families are drawn for a move with a preference for small net margins, and for those on the wrong side.

**Acceptance.** A move that changes welfare by $\Delta < 0$ is kept with probability $\exp(\Delta / \eta)$. The heat $\eta$ falls from £5 to zero, with the square of the tries left.

**Combination.** Let $S_1, \dots, S_n$ be the families taken by the chains, and $U$ the open ones:

- those in some but not all of $S_1, \dots, S_n$
- those of the new offers
- 800 more: first those where the relaxation and the best chain disagree, and then those with the smallest reduced cost

Solve Problem 5 over $U$ and the common families only, with the common ones that are not in $U$ held at 1, and all others left out. It starts from the best chain, so the result is never worse.

**New offers in the relaxation.** Their columns and rows are added to the relaxation without them, which is solved on from its last basis. This takes 0.1 to 0.2 seconds instead of 2, and gives the same bound.

## 8. Rounding

**Prices** round up to the penny, also below zero:

```math
\lambda_{\pi}^{\text{final}} = \frac{\lceil 100 \, \lambda_{\pi} \rceil}{100}
```

**Sales.** The volume $q_{inp}$ sold by an order depends on its type:

- Parent orders, and children accepted in full: all of $a_{inp}$.
- Child orders: $a_{inp} \bar\rho_{in}$ to the nearest MW, with halves up.
- Substitutable child orders: $a_{inp} \bar\rho_{in}$ down to a whole MW.

**Purchases** first round to the nearest MW. In each product window, the difference from rounded sales is then taken off the accepted buy orders with the lowest price, or added to those with the highest price that still have room. What does not fit goes to the buy order with the lowest price, beyond its volume.

Reported welfare is before rounding. Reported procurement cost uses final prices and rounded sales.
