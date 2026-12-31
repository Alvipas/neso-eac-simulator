//! A choice of baskets for every unit, its welfare, and the best answer of one unit to all others.

use crate::book::{Family, Part};
use crate::window::Window;

const EPS: f64 = 1e-9;
/// Precision of the shares of tied children while searching: one part in 2^10. The last step is exact.
const HALVINGS: u32 = 10;

/// A family that is taken, or a run of a flexible group: parts `from..to`.
#[derive(Clone, Debug)]
pub struct Choice {
    pub family: u32,
    pub from: u16,
    pub to: u16,
    pub busy: u64,
    /// Welfare it adds, with the bonus, when it was chosen.
    pub value: f64,
    /// Cost of its parents and tied children.
    pub cost: f64,
    pub fixed: Vec<(u32, f64)>,
    pub children: Vec<(u32, f64, f64)>,
}

pub struct Auction {
    pub families: Vec<Family>,
    pub units: Vec<Vec<u32>>,
}

#[derive(Clone)]
pub struct State {
    pub windows: Vec<Window>,
    /// Worth of one more MW in each window.
    pub prices: Vec<f64>,
    pub chosen: Vec<Vec<Choice>>,
    pub cost: f64,
    pub bonus: f64,
    /// Sum over the windows, kept up to date.
    pub welfare: f64,
}

impl State {
    pub fn new(windows: Vec<Window>, units: usize) -> Self {
        let welfare = windows.iter().map(|w| w.welfare).sum();
        let prices = windows.iter().map(|w| w.price()).collect();
        State { windows, prices, chosen: vec![vec![]; units], cost: 0.0, bonus: 0.0, welfare }
    }

    pub fn value(&self) -> f64 {
        self.welfare - self.cost + self.bonus
    }

    fn rebuild(&mut self, mut touched: Vec<u32>) {
        touched.sort_unstable();
        touched.dedup();
        for w in touched {
            let window = &mut self.windows[w as usize];
            self.welfare -= window.welfare;
            window.rebuild();
            self.welfare += window.welfare;
            self.prices[w as usize] = window.price();
        }
    }

    pub fn remove(&mut self, a: &Auction, units: &[u32]) -> Vec<Vec<Choice>> {
        let mut touched = vec![];
        let out = units.iter().map(|&u| {
            let old = std::mem::take(&mut self.chosen[u as usize]);
            for c in &old {
                self.cost -= c.cost;
                self.bonus -= a.families[c.family as usize].bonus;
                for &(w, mw) in &c.fixed {
                    self.windows[w as usize].fixed -= mw;
                    touched.push(w);
                }
                let mut last = u32::MAX;
                for &(w, _, _) in &c.children {
                    if w != last {
                        self.windows[w as usize].drop_children(u);
                        touched.push(w);
                        last = w;
                    }
                }
            }
            old
        }).collect();
        self.rebuild(touched);
        out
    }

    pub fn put(&mut self, a: &Auction, unit: u32, choices: Vec<Choice>) {
        let mut touched = vec![];
        for c in &choices {
            self.cost += c.cost;
            self.bonus += a.families[c.family as usize].bonus;
            for &(w, mw) in &c.fixed {
                self.windows[w as usize].fixed += mw;
                touched.push(w);
            }
            for &(w, price, mw) in &c.children {
                self.windows[w as usize].add_child(price, mw, unit);
                touched.push(w);
            }
        }
        self.chosen[unit as usize].extend(choices);
        self.rebuild(touched);
    }
}

/// What a part would add at these prices. At the worth of one MW today, no gain can be above it: windows
/// are concave.
pub fn ceiling(price: &[f64], p: &Part) -> f64 {
    let mut v = -p.cost;
    for s in &p.windows {
        let worth = price[s.window as usize];
        v += s.mw * worth;
        for c in p.merit(s) {
            if c.0 < worth {
                v += c.1 * (worth - c.0);
            }
        }
    }
    let mut best: Vec<(i32, f64)> = vec![];
    for t in &p.tied {
        let g = t.legs.iter().map(|&(s, mw)| mw * price[p.windows[s as usize].window as usize]).sum::<f64>() - t.cost;
        if g > 0.0 {
            match best.iter_mut().find(|b| t.group >= 0 && b.0 == t.group) {
                Some(b) => {
                    v += (g - b.1).max(0.0);
                    b.1 = b.1.max(g);
                }
                None => {
                    v += g;
                    best.push((t.group, g));
                }
            }
        }
    }
    v
}

/// Parts taken together, with one share for each tied child.
struct Bundle<'a> {
    windows: &'a [Window],
    parts: Vec<&'a Part>,
    /// MW fixed in each slot, part by part.
    mw: Vec<Vec<f64>>,
    shares: Vec<f64>,
}

impl<'a> Bundle<'a> {
    fn new(windows: &'a [Window], parts: Vec<&'a Part>, shares: Vec<f64>) -> Self {
        let mw = parts.iter().map(|p| {
            let mut m: Vec<f64> = p.windows.iter().map(|s| s.mw).collect();
            for (t, r) in p.tied.iter().zip(&shares) {
                for &(s, q) in &t.legs {
                    m[s as usize] += q * r;
                }
            }
            m
        }).collect();
        Bundle { windows, parts, mw, shares }
    }

    fn part_value(&self, n: usize) -> f64 {
        let p = self.parts[n];
        let gain: f64 = p.windows.iter().zip(&self.mw[n])
            .map(|(s, &mw)| self.windows[s.window as usize].gain(mw, p.merit(s)).0).sum();
        gain - p.cost - p.tied.iter().zip(&self.shares).map(|(t, r)| t.cost * r).sum::<f64>()
    }

    fn value(&self) -> f64 {
        (0..self.parts.len()).map(|n| self.part_value(n)).sum()
    }

    /// What changes when child `up` grows and `down` shrinks: cost, and window, MW now, MW per unit of
    /// share and the merit children for each slot concerned.
    fn direction(&self, up: usize, down: Option<usize>) -> (f64, Vec<(&'a Window, f64, f64, &'a [(f64, f64)])>) {
        let (mut cost, mut legs) = (0.0, Vec::with_capacity(8));
        for (p, m) in self.parts.iter().zip(&self.mw) {
            let first = legs.len();
            let mut add = |t: &crate::book::Tied, sign: f64| {
                cost += sign * t.cost;
                for &(s, q) in &t.legs {
                    let slot = &p.windows[s as usize];
                    let w = &self.windows[slot.window as usize];
                    match legs[first..].iter_mut().find(|l: &&mut (&Window, f64, f64, &[(f64, f64)])| std::ptr::eq(l.0, w)) {
                        Some(l) => l.2 += sign * q,
                        None => legs.push((w, m[s as usize], sign * q, p.merit(slot))),
                    }
                }
            };
            add(&p.tied[up], 1.0);
            if let Some(d) = down {
                add(&p.tied[d], -1.0);
            }
        }
        (cost, legs)
    }

    fn shift(&mut self, child: usize, by: f64) {
        self.shares[child] = (self.shares[child] + by).clamp(0.0, 1.0);
        for (p, m) in self.parts.iter().zip(&mut self.mw) {
            for &(s, q) in &p.tied[child].legs {
                m[s as usize] = (m[s as usize] + q * by).max(0.0);
            }
        }
    }

    /// Move along one direction as long as it pays. Welfare is concave along it.
    fn climb(&mut self, up: usize, down: Option<usize>, most: f64) -> bool {
        if most <= 1e-7 {
            return false;
        }
        let (cost, legs) = self.direction(up, down);
        let slope = |by: f64| legs.iter().map(|&(w, mw, q, merit)| q * w.gain((mw + q * by).max(0.0), merit).1).sum::<f64>() - cost;
        if slope(0.0) <= EPS {
            return false;
        }
        let mut by = most;
        if slope(most) < 0.0 {
            let mut hi = most;
            by = 0.0;
            for _ in 0..HALVINGS {
                let mid = 0.5 * (by + hi);
                if slope(mid) > 0.0 { by = mid } else { hi = mid }
            }
        }
        if by <= 1e-7 {
            return false;
        }
        self.shift(up, by);
        if let Some(d) = down {
            self.shift(d, -by);
        }
        true
    }

    /// Shares of the tied children, one at a time until none improves.
    fn settle(&mut self) {
        let Some(p) = self.parts.first() else { return };
        let groups: Vec<i32> = p.tied.iter().map(|t| t.group).collect();
        for _ in 0..4 {
            let mut moved = false;
            for n in 0..groups.len() {
                let used: f64 = if groups[n] < 0 { self.shares[n] } else {
                    (0..groups.len()).filter(|&k| groups[k] == groups[n]).map(|k| self.shares[k]).sum()
                };
                moved |= self.climb(n, None, 1.0 - used);
                if groups[n] >= 0 {
                    for k in 0..groups.len() {
                        if k != n && groups[k] == groups[n] && self.shares[k] > 0.0 {
                            moved |= self.climb(n, Some(k), self.shares[k]);
                        }
                    }
                }
            }
            if !moved {
                break;
            }
        }
    }

    fn choice(&self, family: u32, from: usize, to: usize) -> Choice {
        let mut c = Choice { family, from: from as u16, to: to as u16, busy: 0, value: self.value(), cost: 0.0,
                             fixed: vec![], children: vec![] };
        for (p, m) in self.parts.iter().zip(&self.mw) {
            c.busy |= p.busy;
            c.cost += p.cost + p.tied.iter().zip(&self.shares).map(|(t, r)| t.cost * r).sum::<f64>();
            for (s, &mw) in p.windows.iter().zip(m) {
                if mw > 0.0 {
                    c.fixed.push((s.window, mw));
                }
                c.children.extend(p.merit(s).iter().map(|k| (s.window, k.0, k.1)));
            }
        }
        c
    }
}

/// The best run of at least `min` windows inside `lo..hi`.
fn best_run(value: &[f64], length: &[usize], min: usize, lo: usize, hi: usize) -> Option<(f64, usize, usize)> {
    let mut best: Option<(f64, usize, usize)> = None;
    for a in lo..hi {
        let (mut v, mut n) = (0.0, 0);
        for b in a..hi {
            v += value[b];
            n += length[b];
            if n >= min && best.map_or(true, |x| v > x.0) {
                best = Some((v, a, b + 1));
            }
        }
    }
    best
}

impl Auction {
    /// Exactly this family, or this run of it, whatever it is worth. Without `settle`, tied children get nothing.
    pub fn exactly(&self, s: &State, family: u32, from: usize, to: usize, settle: bool) -> Option<Choice> {
        let f = &self.families[family as usize];
        let (from, to) = if f.min_run == 0 { (0, 1) } else { (from, to) };
        let parts: Vec<&Part> = f.parts[from..to].iter().flatten().collect();
        if parts.len() != to - from || parts.is_empty() {
            return None;
        }
        let shares = vec![0.0; parts[0].tied.len()];
        let mut b = Bundle::new(&s.windows, parts, shares);
        if settle {
            b.settle();
        }
        let mut c = b.choice(family, from, to);
        c.value += f.bonus;
        Some(c)
    }

    /// The family at full size, whatever it does to the others: all tied children in, one of each
    /// substitutable group, and for a flexible group a run that the going prices favour.
    pub fn full(&self, s: &State, family: u32, going: &[f64], mut pick: impl FnMut(usize) -> usize) -> Option<Choice> {
        let f = &self.families[family as usize];
        let first = f.parts.iter().flatten().next()?;
        let mut shares = vec![0.0; first.tied.len()];
        for n in 0..shares.len() {
            let g = first.tied[n].group;
            if g < 0 {
                shares[n] = 1.0;
            } else if first.tied[..n].iter().all(|t| t.group != g) {
                let same: Vec<usize> = (n..shares.len()).filter(|&k| first.tied[k].group == g).collect();
                shares[same[pick(same.len())]] = 1.0;
            }
        }
        let (from, to) = if f.min_run == 0 { (0, 1) } else {
            let top: Vec<f64> = f.parts.iter().map(|p| p.as_ref().map_or(-1e12, |p| ceiling(going, p))).collect();
            let length: Vec<usize> = f.parts.iter().map(|p| p.as_ref().map_or(1, |p| p.length)).collect();
            // Half of the time only a stretch of the day: going prices are only a guide.
            let n = top.len();
            let (x, y) = if pick(2) == 0 { (0, n) } else { (pick(n), pick(n)) };
            let (_, a, b) = best_run(&top, &length, f.min_run, x.min(y), (x.max(y) + 1).min(n)).or_else(|| best_run(&top, &length, f.min_run, 0, n))?;
            (a, b)
        };
        let parts: Vec<&Part> = f.parts[from..to].iter().flatten().collect();
        if parts.len() < to - from {
            return None;
        }
        Some(Bundle::new(&s.windows, parts, shares).choice(family, from, to))
    }

    /// Ways to take a family that would add welfare now.
    fn ways(&self, s: &State, family: u32, out: &mut Vec<Choice>) {
        let f = &self.families[family as usize];
        if f.min_run == 0 {
            let Some(p) = &f.parts[0] else { return };
            if ceiling(&s.prices, p) + f.bonus > 1e-6 {
                out.extend(self.exactly(s, family, 0, 1, true).filter(|c| c.value > 1e-6));
            }
            return;
        }
        let top: Vec<f64> = f.parts.iter().map(|p| p.as_ref().map_or(-1e12, |p| ceiling(&s.prices, p))).collect();
        let length: Vec<usize> = f.parts.iter().map(|p| p.as_ref().map_or(1, |p| p.length)).collect();
        let n = f.parts.len();
        if best_run(&top, &length, f.min_run, 0, n).map_or(true, |b| b.0 + f.bonus <= 1e-6) {
            return;
        }
        let Some(first) = f.parts.iter().flatten().next() else { return };
        let kids = first.tied.len();
        // Shares are one number for the whole run, and the best run depends on them: try both ends, and adjust.
        let mut starts = vec![vec![0.0; kids]];
        if kids > 0 {
            let mut seen: Vec<i32> = vec![];
            starts.push(first.tied.iter().map(|t| if t.group < 0 || !seen.contains(&t.group) { seen.push(t.group); 1.0 } else { 0.0 }).collect());
        }
        let first_new = out.len();
        for (lo, hi) in [(0, n), (0, n / 2), (n / 2, n)] {
            let mut best: Option<Choice> = None;
            for start in &starts {
                let mut shares = start.clone();
                for _ in 0..3 {
                    let value: Vec<f64> = (0..n).map(|k| if k < lo || k >= hi { 0.0 } else {
                        f.parts[k].as_ref().map_or(-1e12, |p| Bundle::new(&s.windows, vec![p], shares.clone()).value())
                    }).collect();
                    let Some((_, a, b)) = best_run(&value, &length, f.min_run, lo, hi) else { break };
                    let parts: Vec<&Part> = f.parts[a..b].iter().flatten().collect();
                    if parts.len() < b - a {
                        break;
                    }
                    let mut bundle = Bundle::new(&s.windows, parts, shares.clone());
                    bundle.settle();
                    let mut c = bundle.choice(family, a, b);
                    c.value += f.bonus;
                    let same = bundle.shares == shares;
                    shares = bundle.shares;
                    if best.as_ref().map_or(true, |x| c.value > x.value) {
                        best = Some(c);
                    }
                    if same {
                        break;
                    }
                }
            }
            if let Some(c) = best {
                if c.value > 1e-6 && !out[first_new..].iter().any(|x| (x.from, x.to) == (c.from, c.to)) {
                    out.push(c);
                }
            }
        }
    }

    /// The best set of families of a unit that do not overlap, given everybody else. The unit must be
    /// out. `busy` half hours are taken already, `skip` is left out, and `blur` disturbs the values.
    pub fn answer(&self, s: &State, unit: u32, busy: u64, skip: u32, mut blur: impl FnMut() -> f64) -> Vec<Choice> {
        let mut ways = vec![];
        for &f in &self.units[unit as usize] {
            if f != skip {
                self.ways(s, f, &mut ways);
            }
        }
        ways.retain(|c| c.busy & busy == 0);
        if ways.len() < 2 {
            return ways;
        }
        for c in &mut ways {
            c.value *= blur();
        }
        let whole = |m: u64| { let m = m >> m.trailing_zeros(); m & m.wrapping_add(1) == 0 };
        // A second way to take the same flexible group is one of the odd ones too: only one can be taken.
        let (mut runs, mut odd): (Vec<usize>, Vec<usize>) = (0..ways.len())
            .partition(|&n| whole(ways[n].busy) && (n == 0 || ways[n].family != ways[n - 1].family));
        runs.sort_by_key(|&n| 64 - ways[n].busy.leading_zeros());
        odd.sort_by(|&a, &b| ways[b].value.total_cmp(&ways[a].value));
        let mut best = (0.0, vec![]);
        let mut tries = 64;
        fill(&ways, &runs, &odd, 0, 0.0, &mut vec![], &mut best, &mut tries);
        let mut keep = best.1;
        keep.sort_unstable();
        let mut n = 0;
        ways.retain(|_| { n += 1; keep.binary_search(&(n - 1)).is_ok() });
        ways
    }
}

/// The odd ones are tried in or out one by one; the others fill the rest exactly.
#[allow(clippy::too_many_arguments)]
fn fill(ways: &[Choice], runs: &[usize], odd: &[usize], busy: u64, value: f64, with: &mut Vec<usize>,
        best: &mut (f64, Vec<usize>), tries: &mut u32) {
    if *tries == 0 {
        return;
    }
    *tries -= 1;
    let mut top = [0.0f64; 65];
    let mut pick = [usize::MAX; 65];
    let mut next = 0;
    for end in 1..65 {
        top[end] = top[end - 1];
        while next < runs.len() && 64 - ways[runs[next]].busy.leading_zeros() as usize == end {
            let c = &ways[runs[next]];
            let v = top[c.busy.trailing_zeros() as usize] + c.value;
            if v > top[end] + EPS && c.busy & busy == 0 && with.iter().all(|&w| ways[w].family != c.family) {
                top[end] = v;
                pick[end] = runs[next];
            }
            next += 1;
        }
    }
    if value + top[64] > best.0 + EPS {
        let mut set = with.clone();
        let mut end = 64;
        while end > 0 {
            if pick[end] != usize::MAX {
                set.push(pick[end]);
                end = ways[pick[end]].busy.trailing_zeros() as usize;
            } else {
                end -= 1;
            }
        }
        *best = (value + top[64], set);
    }
    for (n, &o) in odd.iter().enumerate() {
        if ways[o].busy & busy == 0 && with.iter().all(|&w| ways[w].family != ways[o].family) {
            with.push(o);
            fill(ways, runs, &odd[n + 1..], busy | ways[o].busy, value + ways[o].value, with, best, tries);
            with.pop();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::search::{begin, run, Config, Rng};

    /// A random small book: single windows, loops with gaps, and flexible groups, in 6 windows.
    fn book(r: &mut Rng) -> (Auction, Vec<Window>) {
        let mut windows = vec![];
        for _ in 0..6 {
            windows.push(Window::new((0..3).map(|n| (30.0 - 9.0 * n as f64, 10.0 + r.below(20) as f64)).collect()));
        }
        let mut a = Auction { families: vec![], units: vec![] };
        for u in 0..5u32 {
            let mut list = vec![];
            for _ in 0..3 {
                let part = |r: &mut Rng, ws: &[u32], tied: bool| {
                    let mw = r.below(12) as f64;
                    let cost: f64 = ws.iter().map(|_| mw * r.below(25) as f64).sum();
                    let price = r.below(25) as f64;
                    let children = if tied { vec![] } else { ws.iter().map(|&w| (w, price, 8.0)).collect() };
                    let ties = if tied { vec![(-1, 8.0 * price * ws.len() as f64, ws.iter().map(|&w| (w, 8.0)).collect())] } else { vec![] };
                    let busy = ws.iter().map(|w| 1u64 << w).sum();
                    Part::new((busy, ws.len(), cost, ws.iter().map(|&w| (w, mw)).collect(), children, ties))
                };
                let f = match r.below(3) {
                    0 => { let w = r.below(6) as u32; Family { unit: u, bonus: 0.0, min_run: 0, parts: vec![Some(part(r, &[w], false))] } }
                    1 => { let w = r.below(4) as u32; Family { unit: u, bonus: 0.0, min_run: 0, parts: vec![Some(part(r, &[w, w + 2], true))] } }
                    _ => Family { unit: u, bonus: 0.0, min_run: 2, parts: (0..6).map(|w| Some(part(r, &[w], true))).collect() },
                };
                list.push(a.families.len() as u32);
                a.families.push(f);
            }
            a.units.push(list);
        }
        (a, windows)
    }

    /// Rules hold, and the books add up, after any number of moves.
    #[test]
    fn a_solution_keeps_the_rules_and_its_accounts() {
        let mut r = Rng::new(5);
        for seed in 0..60 {
            let (a, windows) = book(&mut r);
            let cfg = Config { seed, tries: 800, chains: 1, threads: 1, heat: 10.0, focus: vec![seed as u32 % 5] };
            let best = run(&a, &begin(&a, &windows, &[]), &cfg).remove(0);
            for (u, chosen) in best.chosen.iter().enumerate() {
                let mut busy = 0;
                for (n, c) in chosen.iter().enumerate() {
                    assert!(c.busy & busy == 0, "unit {u} is in two places at once");
                    assert!(chosen[..n].iter().all(|x| x.family != c.family), "a family is taken twice");
                    busy |= c.busy;
                    let f = &a.families[c.family as usize];
                    assert_eq!(f.unit as usize, u);
                    assert!(f.min_run == 0 || (c.to - c.from) as usize >= f.min_run);
                }
            }
            let mut again = State::new(windows.clone(), a.units.len());
            for (u, c) in best.chosen.iter().enumerate() {
                again.put(&a, u as u32, c.clone());
            }
            assert!((again.value() - best.value()).abs() < 1e-6);
            assert!(best.value() >= State::new(windows, a.units.len()).value());
        }
    }

    #[test]
    fn the_number_of_threads_does_not_matter() {
        let (a, windows) = book(&mut Rng::new(9));
        let value = |threads| {
            let cfg = Config { seed: 3, tries: 300, chains: 4, threads, heat: 10.0, focus: vec![] };
            run(&a, &begin(&a, &windows, &[]), &cfg).iter().map(|s| s.value()).collect::<Vec<_>>()
        };
        assert_eq!(value(1), value(4));
    }
}
