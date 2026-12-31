//! The search: take a few units out, let them answer again in another order, and keep what is better.

use crate::book::{Family, Part};
use crate::state::{ceiling, Auction, Choice, State};
use crate::window::{Window, NO_BID};

/// xorshift64*: small, fast and the same on every machine.
pub struct Rng(u64);

impl Rng {
    pub fn new(seed: u64) -> Self {
        let z = seed.wrapping_add(0x9E37_79B9_7F4A_7C15).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        Rng((z ^ (z >> 31)) | 1)
    }

    fn next(&mut self) -> u64 {
        self.0 ^= self.0 >> 12;
        self.0 ^= self.0 << 25;
        self.0 ^= self.0 >> 27;
        self.0.wrapping_mul(0x2545_F491_4F6C_DD1D)
    }

    pub fn below(&mut self, n: usize) -> usize {
        (((self.next() >> 32) * n as u64) >> 32) as usize
    }

    pub fn unit(&mut self) -> f64 {
        (self.next() >> 11) as f64 / (1u64 << 53) as f64
    }

    fn shuffle<T>(&mut self, v: &mut [T]) {
        for i in (1..v.len()).rev() {
            v.swap(i, self.below(i + 1));
        }
    }
}

#[derive(Clone)]
pub struct Config {
    pub seed: u64,
    /// Tries per chain.
    pub tries: usize,
    /// Independent searches. The result depends on their number, and not on the number of threads.
    pub chains: usize,
    pub threads: usize,
    /// GBP: a solution this much worse is still accepted one time in e at the start, and never at the end.
    pub heat: f64,
    /// Units whose windows get most of the attention.
    pub focus: Vec<u32>,
}

/// Families by window, those closest to changing sides first.
struct Near {
    at: Vec<Vec<(f64, u32)>>,
    /// The same by unit.
    of: Vec<Vec<(f64, u32)>>,
    /// The going price in each window: what its dearest accepted offers ask, by MW. The worth of one more
    /// MW is no guide where blocks fill NESO's bid to the last MW: there it is zero.
    going: Vec<f64>,
    /// What each family earns at these prices, less what its unit could earn instead.
    net: Vec<f64>,
    windows: Vec<u32>,
}

const REFRESH: usize = 300;
/// How often the units to take out are found along a chain of windows, and how often a try makes one
/// family change sides instead.
const WALK: f64 = 0.7;
const TURN: f64 = 0.3;
/// Offers on the wrong side of the going price come first, as if this much closer to it.
const WRONG: f64 = 0.1;
/// The part of the volume that sets the going price.
const TOP: f64 = 0.04;

/// What a family would add, or adds, at today's prices.
fn margin(price: &[f64], f: &Family) -> f64 {
    if f.min_run == 0 {
        return f.parts[0].as_ref().map_or(-1e12, |p| ceiling(price, p));
    }
    let (mut best, n) = (f64::NEG_INFINITY, f.parts.len());
    let v: Vec<(f64, usize)> = f.parts.iter().map(|p| p.as_ref().map_or((-1e12, 1), |p: &Part| (ceiling(price, p), p.length))).collect();
    for a in 0..n {
        let (mut sum, mut length) = (0.0, 0);
        for x in &v[a..] {
            sum += x.0;
            length += x.1;
            if length >= f.min_run {
                best = best.max(sum);
            }
        }
    }
    best
}

impl Near {
    fn new(a: &Auction, s: &State, focus: &[bool]) -> Self {
        let mut asks: Vec<Vec<(f64, f64)>> = s.windows.iter().map(|w| w.used()).collect();
        for c in s.chosen.iter().flatten() {
            let mw: f64 = c.fixed.iter().map(|x| x.1).sum();
            for x in &c.fixed {
                asks[x.0 as usize].push((c.cost / mw, x.1));
            }
        }
        let going: Vec<f64> = asks.iter_mut().zip(&s.prices).map(|(v, &worth)| {
            v.sort_unstable_by(|x, y| y.0.total_cmp(&x.0));
            let mut left = TOP * v.iter().map(|x| x.1).sum::<f64>();
            v.iter().find(|x| { left -= x.1; left <= 0.0 }).map_or(worth, |x| x.0)
        }).collect();
        let mut at: Vec<Vec<(f64, u32)>> = vec![vec![]; s.windows.len()];
        let mut of: Vec<Vec<(f64, u32)>> = vec![vec![]; a.units.len()];
        let mut net = vec![0.0; a.families.len()];
        for (u, families) in a.units.iter().enumerate() {
            // What each offer earns, less what the unit gives up for it: the offers it overlaps with.
            let earns: Vec<f64> = families.iter().map(|&n| margin(&going, &a.families[n as usize])).collect();
            let chosen: Vec<(u64, f64, u32)> = s.chosen[u].iter()
                .map(|c| (c.busy, families.iter().position(|&n| n == c.family).map_or(0.0, |k| earns[k]), c.family)).collect();
            for (k, &n) in families.iter().enumerate() {
                if chosen.iter().all(|c| c.2 != n) {
                    let busy = a.families[n as usize].parts.iter().flatten().fold(0, |b, p| b | p.busy);
                    net[n as usize] = earns[k] - chosen.iter().filter(|c| c.0 & busy != 0).map(|c| c.1.max(0.0)).sum::<f64>();
                }
            }
            for c in &chosen {
                let other = families.iter().filter(|&&n| net[n as usize] > 0.0 && chosen.iter().all(|c| c.2 != n))
                    .filter(|&&n| a.families[n as usize].parts.iter().flatten().any(|p| p.busy & c.0 != 0))
                    .map(|&n| net[n as usize]).fold(0.0, f64::max);
                net[c.2 as usize] = if other > 0.0 { c.1.min(-other) } else { c.1 };
            }
            for &n in families {
                let f = &a.families[n as usize];
                let m = net[n as usize] * if chosen.iter().any(|c| c.2 == n) { 1.0 } else { -1.0 };
                let m = if focus[u] { -1.0 } else if m < 0.0 { -m * WRONG } else { m };
                if m < 1e9 {
                    of[u].push((m, n));
                    for p in f.parts.iter().flatten() {
                        for w in &p.windows {
                            at[w.window as usize].push((m, n));
                        }
                    }
                }
            }
        }
        for v in at.iter_mut().chain(&mut of) {
            v.sort_unstable_by(|x, y| x.0.total_cmp(&y.0).then(x.1.cmp(&y.1)));
        }
        let windows = (0..at.len() as u32).filter(|&w| at[w as usize].len() > 1).collect();
        Near { at, of, going, net, windows }
    }

    /// A window where this unit could be instead: that of another of its offers.
    fn elsewhere(&self, a: &Auction, unit: u32, r: &mut Rng) -> Option<u32> {
        let v = &self.of[unit as usize];
        let f = v.get((r.unit().powi(2) * v.len() as f64) as usize)?.1;
        let p = &a.families[f as usize].parts;
        let p = p[r.below(p.len())].as_ref()?;
        Some(p.windows.get(r.below(p.windows.len().max(1)))?.window)
    }

    /// Mostly one of the first in the list.
    fn pick(&self, w: u32, r: &mut Rng) -> u32 {
        let v = &self.at[w as usize];
        v[(r.unit().powi(3) * v.len() as f64) as usize].1
    }
}

/// Take a few units out that compete with each other, and let them answer again in a random order.
fn shake(a: &Auction, s: &mut State, near: &Near, first: u32, w: u32, r: &mut Rng, old: &mut Vec<(u32, Vec<Choice>)>) {
    let mut units = vec![a.families[first as usize].unit];
    let more = 1 + r.below(5);
    let walk = r.unit() < WALK;
    for _ in 0..3 * more {
        if units.len() > more {
            break;
        }
        // Either rivals in the same window, or a chain: where the last unit could go, someone may have to leave.
        let v = if walk { near.elsewhere(a, units[units.len() - 1], r).unwrap_or(w) } else { w };
        let x = a.families[near.pick(v, r) as usize].unit;
        if !units.contains(&x) && (!s.chosen[x as usize].is_empty() || r.unit() < 0.4) {
            units.push(x);
        }
    }
    old.extend(units.iter().copied().zip(s.remove(a, &units)));
    r.shuffle(&mut units);
    let blur = if r.unit() < 0.3 { 0.2 } else { 0.0 };
    for x in units {
        let c = a.answer(s, x, 0, u32::MAX, || 1.0 + blur * (r.unit() - 0.5));
        s.put(a, x, c);
    }
}

/// Make one family change sides, and follow the consequences. Wherever that leaves too much, one of those
/// that earn least answers again; wherever it leaves a hole, one of those that would earn most.
fn turn(a: &Auction, s: &mut State, near: &Near, focus: &[bool], first: u32, r: &mut Rng, old: &mut Vec<(u32, Vec<Choice>)>) {
    fn windows(c: &[Choice], out: &mut Vec<u32>) {
        out.extend(c.iter().flat_map(|c| c.fixed.iter().map(|x| x.0).chain(c.children.iter().map(|x| x.0))));
    }
    let u = a.families[first as usize].unit;
    let taken = s.chosen[u as usize].iter().any(|c| c.family == first);
    let enter = !taken || (focus[u as usize] && r.unit() < 0.7);
    let before = s.remove(a, &[u]).pop().unwrap();
    let mut touched = vec![];
    windows(&before, &mut touched);
    old.push((u, before));
    // One family, or half of the time all it could sell in a stretch of the day: rivals tied over several
    // windows only make room for that.
    let mut forced: Vec<(u32, usize, usize)> = vec![];
    let mut steps = 3 + r.below(10);
    if enter {
        let mut list = vec![first];
        if r.unit() < 0.5 {
            let span = |f: u32| a.families[f as usize].parts.iter().flatten().fold(0, |b, p| b | p.busy);
            let at = span(first);
            let from = (at.trailing_zeros() as usize).saturating_sub(r.below(24));
            let to = (64 - at.leading_zeros() as usize + r.below(24)).min(64);
            let stretch = (u64::MAX << from) & (u64::MAX >> (64 - to));
            list.extend(near.of[u as usize].iter().map(|x| x.1)
                .filter(|&f| f != first && span(f) & !stretch == 0 && margin(&near.going, &a.families[f as usize]) > 0.0));
            steps += 20;
        }
        let (mut busy, mut choices) = (0, vec![]);
        for f in list {
            if let Some(c) = a.full(s, f, &near.going, |n| r.below(n)).filter(|c| c.busy & busy == 0) {
                busy |= c.busy;
                forced.push((f, c.from as usize, c.to as usize));
                choices.push(c);
            }
        }
        if choices.is_empty() {
            return s.put(a, u, old[0].1.clone());
        }
        s.put(a, u, choices);
        let rest = a.answer(s, u, busy, first, || 1.0);
        s.put(a, u, rest);
    } else {
        let c = a.answer(s, u, 0, first, || 1.0);
        s.put(a, u, c);
    }
    windows(&s.chosen[u as usize], &mut touched);
    touched.sort_unstable();
    touched.dedup();
    let (mut missed, mut last) = (0, u);
    while steps > 0 && missed < 8 && !touched.is_empty() {
        let w = touched[r.below(touched.len())];
        let (worth, going) = (s.prices[w as usize], near.going[w as usize]);
        let hole = worth > going;
        let mut best = (f64::INFINITY, u32::MAX);
        if (worth - going).abs() > 1e-6 {
            // Where blocks leave a hole, a bid may pay far more than the going price.
            let scarce = hole && r.unit() < 0.5;
            for &(_, f) in near.at[w as usize].iter().take(100) {
                let x = a.families[f as usize].unit;
                if x == u || x == last || s.chosen[x as usize].iter().any(|c| c.family == f) == hole {
                    continue;
                }
                let m = if scarce { margin(&s.prices, &a.families[f as usize]) } else { near.net[f as usize] };
                let m = m * if hole { -1.0 } else { 1.0 };
                let m = m + 0.5 * m.abs() * (r.unit() - 0.5);
                if m < best.0 {
                    best = (m, x);
                }
            }
        }
        if best.1 == u32::MAX {
            missed += 1;
            continue;
        }
        steps -= 1;
        let x = best.1;
        last = x;
        let before = s.remove(a, &[x]).pop().unwrap();
        let c = a.answer(s, x, 0, u32::MAX, || 1.0);
        windows(&before, &mut touched);
        windows(&c, &mut touched);
        touched.sort_unstable();
        touched.dedup();
        s.put(a, x, c);
        if old.iter().all(|o| o.0 != x) {
            old.push((x, before));
        }
    }
    // Now that there is room, what was put in decides again on its shares, and the rest of the unit too.
    s.remove(a, &[u]);
    if let [(f, from, to)] = forced[..] {
        if let Some(c) = a.exactly(s, f, from, to, true).filter(|c| c.value > 0.0) {
            let busy = c.busy;
            s.put(a, u, vec![c]);
            let rest = a.answer(s, u, busy, f, || 1.0);
            return s.put(a, u, rest);
        }
    }
    let c = a.answer(s, u, 0, u32::MAX, || 1.0);
    s.put(a, u, c);
}

/// One search. Returns the best solution it met.
fn chain(a: &Auction, start: &State, cfg: &Config, seed: u64) -> State {
    let mut r = Rng::new(seed);
    let mut focus = vec![false; a.units.len()];
    let mut own_windows: Vec<u32> = vec![];
    for &u in &cfg.focus {
        focus[u as usize] = true;
        for &f in &a.units[u as usize] {
            own_windows.extend(a.families[f as usize].parts.iter().flatten().flat_map(|p| p.windows.iter().map(|w| w.window)));
        }
    }
    own_windows.sort_unstable();
    own_windows.dedup();

    let mut s = start.clone();
    let (mut now, mut best) = (s.value(), s.value());
    let mut kept = s.chosen.clone();
    let mut stale: Vec<u32> = vec![]; // units that differ from the best solution
    let mut near = Near::new(a, &s, &focus);
    if near.windows.is_empty() || cfg.tries == 0 {
        return s;
    }
    for n in 0..cfg.tries {
        if n % REFRESH == REFRESH - 1 {
            near = Near::new(a, &s, &focus);
            s.welfare = s.windows.iter().map(|w| w.welfare).sum();
            now = s.value();
        }
        let left = 1.0 - n as f64 / cfg.tries as f64;
        let heat = cfg.heat * left * left;
        let w = if !own_windows.is_empty() && r.unit() < 0.7 { own_windows[r.below(own_windows.len())] }
                else { near.windows[r.below(near.windows.len())] };

        if near.at[w as usize].is_empty() {
            continue;
        }

        let first = near.pick(w, &mut r);
        let mut old: Vec<(u32, Vec<Choice>)> = vec![];
        if r.unit() < TURN {
            turn(a, &mut s, &near, &focus, first, &mut r, &mut old);
        } else {
            shake(a, &mut s, &near, first, w, &mut r, &mut old);
        }

        let new = s.value();
        if new >= now || (heat > 0.0 && new > now + heat * r.unit().max(1e-300).ln()) {
            now = new;
            for (x, _) in &old {
                if !stale.contains(x) {
                    stale.push(*x);
                }
            }
            if now > best + 1e-6 {
                best = now;
                for x in stale.drain(..) {
                    kept[x as usize] = s.chosen[x as usize].clone();
                }
            }
        } else {
            let units: Vec<u32> = old.iter().map(|x| x.0).collect();
            s.remove(a, &units);
            for (x, c) in old {
                s.put(a, x, c);
            }
            now = s.value();
        }
    }
    s.remove(a, &stale);
    for x in stale {
        s.put(a, x, kept[x as usize].clone());
    }
    s
}

/// A state with these families taken: family and, for flexible groups, parts from and to. A family that
/// overlaps an earlier one of its unit, or for which NESO has no bid left, is left out.
pub fn begin(a: &Auction, windows: &[Window], known: &[(u32, usize, usize)]) -> State {
    let mut s = State::new(windows.to_vec(), a.units.len());
    let mut by_unit: Vec<Vec<(u32, usize, usize)>> = vec![vec![]; a.units.len()];
    for k in known {
        let u = a.families[k.0 as usize].unit as usize;
        if a.units[u].contains(&k.0) {
            by_unit[u].push(*k);
        }
    }
    // All parents first. Then the tied children, twice, because their shares depend on what the others do.
    for pass in 0..3 {
        for (u, list) in by_unit.iter().enumerate().filter(|x| !x.1.is_empty()) {
            s.remove(a, &[u as u32]);
            let mut busy = 0;
            for &(f, from, to) in list {
                if let Some(c) = a.exactly(&s, f, from, to, pass > 0).filter(|c| c.busy & busy == 0 && c.value > -NO_BID / 2.0) {
                    busy |= c.busy;
                    s.put(a, u as u32, vec![c]);
                }
            }
        }
    }
    s
}

/// Families from the least to the most decided: how far each is from changing sides, in GBP. With `units`,
/// only those that compete with them for some window.
pub fn undecided(a: &Auction, s: &State, units: &[u32]) -> Vec<(f64, u32)> {
    let windows = |f: u32| a.families[f as usize].parts.iter().flatten().flat_map(|p| p.windows.iter().map(|w| w.window as usize));
    let mut near_them = vec![units.is_empty(); s.windows.len()];
    for w in units.iter().flat_map(|&u| &a.units[u as usize]).flat_map(|&f| windows(f)) {
        near_them[w] = true;
    }
    let near = Near::new(a, s, &vec![false; a.units.len()]);
    let mut out: Vec<(f64, u32)> = near.of.into_iter().flatten().filter(|x| windows(x.1).any(|w| near_them[w])).collect();
    out.sort_unstable_by(|x, y| x.0.total_cmp(&y.0).then(x.1.cmp(&y.1)));
    out
}

/// Independent searches from the same start: the last solution of every chain.
pub fn run(a: &Auction, start: &State, cfg: &Config) -> Vec<State> {
    let next = std::sync::atomic::AtomicUsize::new(0);
    let done = std::sync::Mutex::new(vec![]);
    std::thread::scope(|scope| {
        for _ in 0..cfg.threads.clamp(1, cfg.chains.max(1)) {
            scope.spawn(|| loop {
                let n = next.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
                if n >= cfg.chains {
                    break;
                }
                let s = chain(a, start, cfg, cfg.seed.wrapping_mul(1_000_003).wrapping_add(n as u64));
                done.lock().unwrap().push((n, s));
            });
        }
    });
    let mut list = done.into_inner().unwrap();
    list.sort_by_key(|x| x.0);
    list.into_iter().map(|x| x.1).collect()
}
