//! One product in one window: NESO's bids against the volume that sellers put in.

const EPS: f64 = 1e-9;
/// Cost of each MW that NESO has no bid for. No real gain comes near it, so such solutions never win.
pub const NO_BID: f64 = 1e6;

/// Prices are in GBP per MW for the whole window.
#[derive(Clone, Default)]
pub struct Window {
    /// NESO's bids, dearest first: price, MW.
    bids: Vec<(f64, f64)>,
    /// MW that must be bought: parents, and children tied to other windows or products.
    pub fixed: f64,
    /// Children of accepted baskets that can be taken in part, cheapest first: price, MW, unit.
    children: Vec<(f64, f64, u32)>,
    /// What each further MW would be worth, best first: price, MW. It meets an unmet bid or replaces a child.
    curve: Vec<(f64, f64)>,
    pub welfare: f64,
}

impl Window {
    pub fn new(mut bids: Vec<(f64, f64)>) -> Self {
        bids.retain(|b| b.1 > 0.0);
        bids.sort_by(|a, b| b.0.total_cmp(&a.0));
        let mut w = Window { bids, ..Default::default() };
        w.rebuild();
        w
    }

    pub fn add_child(&mut self, price: f64, mw: f64, unit: u32) {
        let at = self.children.partition_point(|c| (c.0, c.2) <= (price, unit));
        self.children.insert(at, (price, mw, unit));
    }

    pub fn drop_children(&mut self, unit: u32) {
        self.children.retain(|c| c.2 != unit);
    }

    /// Clear the window: fixed volume first, then children in merit order while a bid pays more.
    pub fn rebuild(&mut self) {
        self.curve.clear();
        let (mut value, mut fixed, mut bid) = (0.0, self.fixed, 0);
        let mut open = self.bids.first().map_or(0.0, |b| b.1);
        while fixed > EPS {
            if bid == self.bids.len() {
                self.welfare = value - NO_BID * fixed;
                return;
            }
            let t = fixed.min(open);
            value += t * self.bids[bid].0;
            fixed -= t;
            open -= t;
            if open <= EPS {
                bid += 1;
                open = self.bids.get(bid).map_or(0.0, |b| b.1);
            }
        }
        let (mut child, mut spare) = (0, self.children.first().map_or(0.0, |c| c.1));
        while bid < self.bids.len() && child < self.children.len() && self.children[child].0 < self.bids[bid].0 {
            let t = open.min(spare);
            value += t * (self.bids[bid].0 - self.children[child].0);
            open -= t;
            spare -= t;
            if open <= EPS {
                bid += 1;
                open = self.bids.get(bid).map_or(0.0, |b| b.1);
            }
            if spare <= EPS {
                child += 1;
                spare = self.children.get(child).map_or(0.0, |c| c.1);
            }
        }
        self.welfare = value;
        // Unmet bids from here down, and the children in use from here back.
        let mut used = self.children.get(child).map_or(0.0, |c| c.1 - spare);
        loop {
            while used <= EPS && child > 0 {
                child -= 1;
                used = self.children[child].1;
            }
            let has_child = used > EPS;
            match self.bids.get(bid) {
                Some(b) if !has_child || b.0 >= self.children[child].0 => {
                    self.curve.push((b.0, open));
                    bid += 1;
                    open = self.bids.get(bid).map_or(0.0, |b| b.1);
                }
                _ if has_child => {
                    self.curve.push((self.children[child].0, used));
                    used = 0.0;
                }
                _ => break,
            }
        }
    }

    /// Worth of the first further MW.
    #[inline]
    pub fn price(&self) -> f64 {
        self.curve.first().map_or(-NO_BID, |c| c.0)
    }

    /// Welfare gained by `mw` of fixed volume and then by `children` (price, MW; cheapest first),
    /// before the cost of the fixed volume. Also the worth of one more fixed MW after that.
    #[inline]
    pub fn gain(&self, mw: f64, children: &[(f64, f64)]) -> (f64, f64) {
        let (mut left, mut value, mut n) = (mw, 0.0, 0);
        let mut room = self.curve.first().map_or(0.0, |c| c.1);
        while left > EPS {
            let Some(c) = self.curve.get(n) else { return (value - NO_BID * left, -NO_BID) };
            let t = left.min(room);
            value += t * c.0;
            left -= t;
            room -= t;
            if room <= EPS {
                n += 1;
                room = self.curve.get(n).map_or(0.0, |c| c.1);
            }
        }
        let mut worth = self.curve.get(n).map_or(-NO_BID, |c| c.0);
        for &(price, mw) in children {
            let mut left = mw;
            while left > EPS {
                match self.curve.get(n) {
                    Some(c) if c.0 > price => {
                        let t = left.min(room);
                        value += t * (c.0 - price);
                        left -= t;
                        room -= t;
                        if room <= EPS {
                            n += 1;
                            room = self.curve.get(n).map_or(0.0, |c| c.1);
                        }
                    }
                    _ => break,
                }
            }
            worth = self.curve.get(n).map_or(-NO_BID, |c| c.0);
            if left > EPS || worth <= price {
                // This child is taken in part, or just in full: one more MW replaces it, or meets the next bid.
                worth = worth.max(if left < mw - EPS { price } else { -NO_BID });
                break;
            }
        }
        (value, worth)
    }

    /// Price and MW of the children in use.
    pub fn used(&self) -> Vec<(f64, f64)> {
        let worth = self.price();
        self.children.iter().take_while(|c| c.0 <= worth).map(|c| (c.0, c.1)).collect()
    }

    /// MW taken of each child in use: unit, MW.
    pub fn taken(&self) -> Vec<(u32, f64)> {
        let total: f64 = self.bids.iter().map(|b| b.1).sum();
        let (mut room, mut out) = (total - self.fixed, vec![]);
        let mut served = self.fixed;
        for &(price, mw, unit) in &self.children {
            // Bids above this child's price are what it can still serve.
            let worth: f64 = self.bids.iter().filter(|b| b.0 > price).map(|b| b.1).sum();
            let t = mw.min(worth - served).min(room);
            if t <= EPS {
                break;
            }
            out.push((unit, t));
            served += t;
            room -= t;
        }
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn window() -> Window {
        let mut w = Window::new(vec![(20.0, 50.0), (5.0, 50.0)]);
        w.fixed = 10.0;
        w.add_child(2.0, 30.0, 1);
        w.add_child(8.0, 30.0, 2);
        w.rebuild();
        w
    }

    #[test]
    fn children_are_taken_in_merit_order() {
        let w = window(); // 10 fixed, 30 at 2, 10 of 30 at 8; the bid at 5 pays less than 8
        assert_eq!(w.welfare, 10.0 * 20.0 + 30.0 * 18.0 + 10.0 * 12.0);
        assert_eq!(w.taken(), vec![(1, 30.0), (2, 10.0)]);
        assert_eq!(w.price(), 8.0);
    }

    /// `gain` must equal the difference between two cleared windows, whatever is added.
    #[test]
    fn gain_is_exact() {
        let w = window();
        for fixed in [0.0, 4.0, 10.0, 25.0, 60.0, 90.0] {
            for (price, mw) in [(1.0, 0.0), (1.0, 5.0), (3.0, 40.0), (7.0, 20.0), (30.0, 9.0)] {
                let mut after = w.clone();
                after.fixed += fixed;
                after.add_child(price, mw, 9);
                after.rebuild();
                let (g, worth) = w.gain(fixed, &[(price, mw)]);
                assert!((g - (after.welfare - w.welfare)).abs() < 1e-6, "{fixed} {price} {mw}");
                assert_eq!(worth, after.price(), "{fixed} {price} {mw}");
            }
        }
    }
}
