# Mathematical formulation

The programs that `clear(request, options)` solves, and the heuristics around them. It describes the code in [`volumes.py`](../src/eac/engine/volumes.py), [`prices.py`](../src/eac/engine/prices.py), [`result.py`](../src/eac/engine/result.py) and [`clear.py`](../src/eac/engine/clear.py). Where each rule comes from is in [market-rules.md](market-rules.md).

1. [Nomenclature](#1-nomenclature)
2. [Problem 1: volumes (mixed-integer linear program)](#2-problem-1-volumes)
3. [Problem 2: prices (linear program)](#3-problem-2-prices)
4. [Problem 3: ties between prices (quadratic program)](#4-problem-3-ties-between-prices)
5. [Problem 4: volumes with price cuts (mixed-integer linear program)](#5-problem-4-volumes-with-price-cuts)
6. [Problem 5: restricted volumes (mixed-integer linear program)](#6-problem-5-restricted-volumes)
7. [Heuristics](#7-heuristics)
8. [Rounding](#8-rounding)

## 1. Nomenclature

Symbols used by more than one problem. Each problem then lists what it uses and adds its own.

**Conventions.** Sets are calligraphic capitals, parameters are Roman or Greek letters defined as data, and variables are $w, x, y, r, s, z, \theta, \lambda, \varepsilon$. A bar, as in $\bar{y}$, is a value found by an earlier problem. Volumes are in MW, prices in £/MW/h, windows in hours and money in £.

### Sets and indices

| Symbol | Meaning |
|---|---|
| $p$ | product (DCL, DCH, DML, DMH, DRL, DRH, PQR, NQR, PBR, NBR, PSR, NSR) |
| $k = (p, t) \in \mathcal{K}$ | product window: product $p$ in the window that starts at $t$ |
| $\pi \in \Pi$ | price zone: one product window, or all the product windows of a linked window |
| $\pi(k)$ | price zone of product window $k$ |
| $i \in \mathcal{B}$ | basket; $u(i)$ is its unit and $t(i)$ the start of its window |
| $n$ | order within a basket; $n = 0$ is the parent |
| $f \in \mathcal{F}$ | family: what is tied together, that is a single basket, a loop, or a flexible group (which may also be looped) |
| $g \in \mathcal{G}$ | flexible group; $\mathcal{G}_f$ are those of family $f$ |
| $e \in \mathcal{E}$ | block: baskets that are switched on by the same decision (see below) |
| $e(i)$ | block of basket $i$ |
| $\mathcal{N}^{C}_{e}, \mathcal{N}^{S}_{e}$ | child orders and substitutable child orders of block $e$ |
| $b \in \mathcal{D}$ | buy order; $k(b)$ is its product window |

**Blocks.** A flexible group that can only be taken whole, because its minimum run is all its windows, is one block. Any other flexible group has one block per window, except that the windows of a linked window form one block together. Every basket outside a flexible group is a block of its own. All baskets of a block have the same orders, so order $n$ of a block means order $n$ of each of its baskets.

$\mathcal{E}^{F}_{g}$ are the blocks of a flexible group $g$ that is not taken whole, in time order, and $\mathcal{E}^{F}$ is the union over all such groups. $\mathcal{E}^{W}$ are the other blocks.

### Parameters

| Symbol | Unit | Meaning |
|---|---|---|
| $h_i, h_k, h_b$ | h | length of the window of basket $i$, product window $k$ or buy order $b$ |
| $a_{inp}$ | MW | volume of product $p$ in order $n$ of basket $i$ |
| $c_{inp}$ | £/MW/h | price asked for it |
| $d_b$ | MW | volume of buy order $b$ |
| $v_b$ | £/MW/h | price of buy order $b$ |
| $m_g$ | windows | minimum run of flexible group $g$. Assumed to be at most its number of windows; the engine does not check |
| $\underline{\lambda}_{\pi}, \overline{\lambda}_{\pi}$ | £/MW/h | price limits |
| $T$ | s | time limit (`time_limit`, 120) |

The amount asked for order $n$ of a whole block is

```math
C_{en} = \sum_{i \in e} h_i \sum_{p} a_{inp} \, c_{inp}
```

## 2. Problem 1: volumes

Chooses the accepted orders. Prices do not appear: see [why two programs are enough](engine.md#why-two-programs-are-enough).

### Sets

$\mathcal{K}$, $\mathcal{B}$, $\mathcal{F}$, $\mathcal{G}$, $\mathcal{E}$, $\mathcal{E}^{W}$, $\mathcal{E}^{F}_{g}$, $\mathcal{N}^{C}_{e}$, $\mathcal{N}^{S}_{e}$ and $\mathcal{D}$ from the nomenclature, and:

| Symbol | Meaning |
|---|---|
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

The switch of a block is short for one of the two binary variables. The parent order is accepted when the switch is 1:

```math
X_e =
\begin{cases}
w_{f(e)} & e \in \mathcal{E}^{W} \\
x_e & e \in \mathcal{E}^{F}
\end{cases}
```

So all the baskets of a loop share the variable $w_f$, which is what makes the loop all or nothing.

### Objective function

Maximise welfare, the value of accepted buy orders minus the amount asked by accepted sell orders:

```math
\max \; W = \sum_{b \in \mathcal{D}} h_b \, d_b \, v_b \, z_b
- \sum_{e \in \mathcal{E}} \Big( C_{e0} \, X_e + \sum_{n \in \mathcal{N}^{C}_{e} \cup \mathcal{N}^{S}_{e}} C_{en} \, y_{en} \Big)
```

### Constraints

**Balance.** Sales equal purchases in every product window:

```math
\sum_{\substack{i \in \mathcal{B} \\ t(i) = t}} \Big( a_{i0p} \, X_{e(i)} + \sum_{n \ge 1} a_{inp} \, y_{e(i)n} \Big)
= \sum_{b \in \mathcal{D}_k} d_b \, z_b
\qquad \forall k = (p, t) \in \mathcal{K}
\tag{1.1}
```

**Child orders** need their parent, and substitutable ones share its capacity:

```math
y_{en} \le X_e \qquad \forall e \in \mathcal{E}, \; n \in \mathcal{N}^{C}_{e}
\tag{1.2}
```

```math
\sum_{n \in \mathcal{N}^{S}_{e}} y_{en} \le X_e \qquad \forall e \in \mathcal{E}
\tag{1.3}
```

**One basket at a time** for each unit, across services. A loop counts once in each half hour:

```math
\sum_{X \in \Omega_{u\tau}} X \le 1 \qquad \forall u, \tau
\tag{1.4}
```

**Flexible groups** run once, for at least their minimum. Here $e^{-}$ is the block before $e$, and $x_{e^{-}} = 0$ for the first one:

```math
x_e \le w_f \qquad \forall f, \; g \in \mathcal{G}_f, \; e \in \mathcal{E}^{F}_{g}
\tag{1.5}
```

```math
x_e - x_{e^{-}} \le s_e \qquad \forall g, \; e \in \mathcal{E}^{F}_{g}
\tag{1.6}
```

```math
\sum_{e \in \mathcal{E}^{F}_{g}} s_e \le w_f \qquad \forall f, \; g \in \mathcal{G}_f
\tag{1.7}
```

```math
\sum_{e \in \mathcal{E}^{F}_{g}} \lvert e \rvert \, x_e \ge m_g \, w_f \qquad \forall f, \; g \in \mathcal{G}_f
\tag{1.8}
```

A run that starts at most once has no gaps, so (1.8) on the total length is enough for the minimum run.

**Same volume in every window of a run.** The shares equal $r_{gn}$ where the group is on, and are zero elsewhere by (1.2) and (1.3):

```math
r_{gn} + x_e - 1 \; \le \; y_{en} \; \le \; r_{gn}
\qquad \forall g, \; e \in \mathcal{E}^{F}_{g}, \; n \in \mathcal{N}^{C}_{e} \cup \mathcal{N}^{S}_{e}
\tag{1.9}
```

**Buy families.** In a substitutable family the shares add to at most 1, and a joined family has a single share:

```math
\sum_{b \in \mathcal{D}_{\phi}} z_b \le 1 \qquad \forall \phi \in \Phi
\tag{1.10}
```

```math
z_b = z_{b'} \qquad \forall \psi \in \Psi, \; b, b' \in \mathcal{D}_{\psi}
\tag{1.11}
```

**Linked windows** covered in part cannot be delivered:

```math
X_e = 0 \qquad \forall e \in \mathcal{E}^{0}
\tag{1.12}
```

**Domains:**

```math
w_f, \, x_e \in \lbrace 0, 1 \rbrace, \qquad s_e, \, y_{en}, \, r_{gn}, \, z_b \in [0, 1]
\tag{1.13}
```

The code has no rows for (1.11) and (1.12): a joined family is one column, and a blocked switch has an upper bound of 0.

### Screening

Child orders that can never add welfare are left out before solving. With $\hat{v}_k$ the highest buy price in product window $k$ (0 if none is positive), child order $n$ is dropped from block $e \in \mathcal{E}^{W}$ when

```math
C_{en} > \sum_{i \in e} h_i \sum_{p} a_{inp} \, \hat{v}_{(p, t(i))}
```

and from a flexible group when this holds in each of its windows. This is exact, not a heuristic: buy orders can be cut to any share, so rejecting such an order and cutting purchases by the same volume never lowers welfare. The exceptions are joined buy families, whose shares cannot be cut one window at a time. NESO's data has none.

## 3. Problem 2: prices

Finds the cheapest prices at which no accepted seller loses money, with the volumes of Problem 1 fixed.

### Sets

$\Pi$, $\mathcal{B}$, $\mathcal{F}$, $\mathcal{G}$ and $\mathcal{D}$ from the nomenclature, and:

| Symbol | Meaning |
|---|---|
| $\mathcal{L}$ | sets of accepted basket orders $(i, n)$ that must not lose money together |
| $\mathcal{D}^{\text{cap}}$ | accepted buy orders without paradoxical acceptance and with $v_b < \overline{\lambda}_{\pi(k(b))}$ |

$\mathcal{L}$ holds one set $\ell$ for each of these:

1. **Family:** all accepted orders of a family. The surplus of a loop is pooled.
2. **Child order:** each accepted child outside a flexible group, alone.
3. **Child order over a run:** each accepted child of a flexible group, over all the windows of the run.
4. **Ends of a run:** if the accepted blocks of group $g$ are $e_1, \dots, e_R$ in time order, all accepted orders of the first $j$ blocks, for every $j < R$ that leaves a run of at least $m_g$ windows; and the same for the last $j$ blocks:

```math
\lbrace e_1, \dots, e_j \rbrace \;\; \text{and} \;\; \lbrace e_{R-j+1}, \dots, e_R \rbrace
\qquad \text{with} \quad \sum_{\text{other blocks}} \lvert e \rvert \ge m_g
```

Set 4 is not in NESO's documents. It was [found in its prices](replication.md#rules-found-in-the-data).

### Parameters

| Symbol | Unit | Meaning |
|---|---|---|
| $\bar{\rho}_{in}$ | – | accepted share of order $n$ of basket $i$: $\bar{X}_{e(i)}$ for the parent, $\bar{y}_{e(i)n}$ for a child |
| $Q_{\ell\pi}$ | MW·h | accepted volume of set $\ell$ in price zone $\pi$ |
| $A_{\ell}$ | £ | amount asked by set $\ell$ |
| $V_{\pi}$ | MW·h | accepted volume in price zone $\pi$, rounded to 0.01 |
| $\underline{\lambda}_{\pi}, \overline{\lambda}_{\pi}$ | £/MW/h | price limits |
| $M$ | – | penalty factor, $10^4$ |
| $\delta$ | – | small weight, $10^{-3}$ |

```math
Q_{\ell\pi} = \sum_{(i,n) \in \ell} \; \sum_{p \,:\, \pi(p, t(i)) = \pi} h_i \, a_{inp} \, \bar{\rho}_{in},
\qquad
A_{\ell} = \sum_{(i,n) \in \ell} \; \sum_{p} h_i \, a_{inp} \, c_{inp} \, \bar{\rho}_{in}
```

```math
V_{\pi} = \sum_{i \in \mathcal{B}} \sum_{n} \; \sum_{p \,:\, \pi(p, t(i)) = \pi} h_i \, a_{inp} \, \bar{\rho}_{in}
```

### Variables

| Symbol | Domain | Meaning |
|---|---|---|
| $\lambda_{\pi}$ | within limits | clearing price of price zone $\pi$ |
| $\varepsilon_b$ | $\ge 0$ | how far the price exceeds the limit of buy order $b \in \mathcal{D}^{\text{cap}}$ |

### Objective function

Minimise procurement cost. The other terms price the zones where nothing clears as near zero as possible, and allow a buyer's limit to be broken only when nothing else works:

```math
\min \; \sum_{\pi \,:\, V_{\pi} > 0} V_{\pi} \, \lambda_{\pi}
\; + \; \delta \sum_{\pi \,:\, V_{\pi} = 0} \lambda_{\pi}
\; + \; M \sum_{b \in \mathcal{D}^{\text{cap}}} \big( V_{\pi(k(b))} + 1 \big) \, \varepsilon_b
```

### Constraints

**No accepted seller loses money:**

```math
\sum_{\pi \in \Pi} Q_{\ell\pi} \, \lambda_{\pi} \ge A_{\ell} \qquad \forall \ell \in \mathcal{L}
\tag{2.1}
```

**Buyers that may not lose money:**

```math
\lambda_{\pi(k(b))} - \varepsilon_b \le \max \big( v_b, \; \underline{\lambda}_{\pi(k(b))} \big) \qquad \forall b \in \mathcal{D}^{\text{cap}}
\tag{2.2}
```

**Price limits.** Zones where nothing clears are not priced below zero:

```math
\underline{\lambda}_{\pi} \le \lambda_{\pi} \le \overline{\lambda}_{\pi} \quad \text{if } V_{\pi} > 0,
\qquad
\max(\underline{\lambda}_{\pi}, 0) \le \lambda_{\pi} \le \overline{\lambda}_{\pi} \quad \text{if } V_{\pi} = 0
\tag{2.3}
```

```math
\varepsilon_b \ge 0 \qquad \forall b \in \mathcal{D}^{\text{cap}}
\tag{2.4}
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

$Q$, $A$ and the limits of Problem 2, and its solution $\bar{\lambda}$, $\bar{\varepsilon}$.

### Variables

$\lambda_{\pi}$, the final clearing prices.

### Objective function

```math
\min \; \sum_{\pi \in \Pi} \lambda_{\pi}^{2}
```

A linked window counts once, whatever its length.

### Constraints

Those of Problem 2, (2.1) to (2.3), with $\varepsilon_b = \bar{\varepsilon}_b$, and:

```math
\sum_{\pi \in \Pi} Q_{\ell\pi} \, \lambda_{\pi} = A_{\ell} \qquad \forall \ell \in \mathcal{L}^{*}
\tag{3.1}
```

```math
\lambda_{\pi(k(b))} = \max \big( v_b, \; \underline{\lambda}_{\pi(k(b))} \big) + \bar{\varepsilon}_b \qquad \forall b \in \mathcal{D}^{*}
\tag{3.2}
```

```math
\lambda_{\pi} = \bar{\lambda}_{\pi} \qquad \forall \pi \in \Pi^{*}
\tag{3.3}
```

By complementary slackness, (3.1) to (3.3) describe exactly the prices of minimum cost, without a constraint on the cost itself, which is badly scaled. If the quadratic program fails, the prices of Problem 2 are kept.

## 5. Problem 4: volumes with price cuts

Solved only when Problem 2 has to break the limit of a buy order that may not lose money, by more than £0.005. It is Problem 1 plus one cut for each conflict found so far.

### Sets

Those of Problem 1, and:

| Symbol | Meaning |
|---|---|
| $\mathcal{C}$ | conflicts found so far |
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

```math
z_{b_c} \le \theta_c \qquad \forall c \in \mathcal{C}
\tag{4.1}
```

```math
\sum_{X \in \Omega_c} X + \theta_c \le \lvert \Omega_c \rvert \qquad \forall c \in \mathcal{C}
\tag{4.2}
```

The buy order and all the baskets of the conflict can no longer be accepted together.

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

```math
\chi_j = \hat{\chi}_j \qquad \forall j \in \mathcal{J}^{\text{hold}}
\tag{5.1}
```

Every solution is valid for the full problem, so its welfare is a lower bound. The upper bound always comes from the full problem.

## 7. Heuristics

An auction from 2026 has about 12,000 binary variables, and HiGHS does not prove the optimum of Problem 1 in two minutes. The heuristics find good volumes in that time. Problems 2 and 3 are solved exactly, in about 0.1 seconds.

The order is: 7.1, 7.2, 7.3 until the time is up, then Problems 2 and 3. If a buyer's limit is broken, 7.5 and again from 7.1.

It stops early when the full problem is solved, or when the bound $\overline{W}$ and the welfare $W$ of the best solution meet:

```math
\overline{W} - W \le \max \big( 10^{-4}, \; \gamma \lvert W \rvert \big)
```

where $\gamma$ is the option `gap` (0 by default). The response reports $(\overline{W} - W) / \max(1, \lvert W \rvert)$.

### 7.1 First solution: rounding the relaxation

1. Solve the relaxation of the problem, with every $\chi_j \in [0, 1]$. Call its solution $\tilde{\chi}$.
2. Solve Problem 5 for at most $0.15 T$, holding the choices that the relaxation has already settled:

```math
\hat{\chi}_j =
\begin{cases}
0 & \tilde{\chi}_j < 10^{-6} \\
1 & \tilde{\chi}_j > 1 - 10^{-6}
\end{cases}
```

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

### 7.5 Price cuts

When $\varepsilon_b > 0.005$ for some $b \in \mathcal{D}^{\text{cap}}$, find the baskets that forced the price. Start from the price zone $\pi(k(b))$. Take every row of (2.1) with a shadow price other than zero that shares a price zone with those reached so far, add the zones and the family of that row, and repeat until nothing is added. The accepted switches of those families are $\Omega_c$.

Add the cut, solve Problem 4 with limit $\max(T / 4, 1)$, and solve Problems 2 and 3 again. Repeat until no limit is broken, or for `max_price_cuts` rounds (20). If a limit is still broken then, the response says so in `notes`.

This is a repair and not exact. A cut also rules out combinations with the same baskets but other child shares, which might have had valid prices, and the bound then refers to the problem with the cuts. No real auction tested has needed it.

## 8. Rounding

**Prices** round up to the penny, also below zero:

```math
\lambda^{\text{final}}_{\pi} = \frac{\lceil 100 \, \lambda_{\pi} \rceil}{100}
```

**Sales.** Parent orders, and children accepted in full, keep their volume. Other children round to the nearest MW, and substitutable children down:

```math
q_{inp} =
\begin{cases}
\big\lfloor a_{inp} \, \bar{\rho}_{in} + \tfrac{1}{2} \big\rfloor & \text{child order} \\
\big\lfloor a_{inp} \, \bar{\rho}_{in} \big\rfloor & \text{substitutable child order}
\end{cases}
```

**Purchases** first round to the nearest MW. In each product window, the difference from rounded sales is then taken off the accepted buy orders with the lowest price, or added to those with the highest price that still have room. What does not fit goes to the buy order with the lowest price, beyond its volume.

Reported welfare is before rounding. Reported procurement cost uses final prices and rounded sales.
