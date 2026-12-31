//! What sellers offer, in the shape the search needs.

/// A child whose share is one number across windows or products, so that it is not in merit order alone.
#[derive(Clone)]
pub struct Tied {
    /// Children with the same group are substitutable: their shares add up to at most 1. -1 stands alone.
    pub group: i32,
    pub cost: f64,
    /// Position in `Part::windows`, MW.
    pub legs: Vec<(u32, f64)>,
}

/// One product and window that a part delivers in.
#[derive(Clone)]
pub struct Slot {
    pub window: u32,
    /// MW of the parents.
    pub mw: f64,
    /// Its children in merit order: a range of `Part::children`.
    pub from: u32,
    pub to: u32,
}

/// Baskets that are taken together or not at all.
#[derive(Clone)]
pub struct Part {
    /// Half hours of the day in which the unit is busy.
    pub busy: u64,
    /// Windows it counts for in the minimum run of a flexible group.
    pub length: usize,
    pub cost: f64,
    pub windows: Vec<Slot>,
    pub children: Vec<(f64, f64)>,
    pub tied: Vec<Tied>,
}

#[derive(Clone)]
pub struct Family {
    pub unit: u32,
    /// GBP added for taking it. Only breaks ties; not part of welfare.
    pub bonus: f64,
    /// Zero for a family taken whole, which then has one part. Else its parts are the windows of a
    /// flexible group, in order, and any run of them of this length can be taken. An empty one never can.
    pub min_run: usize,
    pub parts: Vec<Option<Part>>,
}

/// As it comes from Python: busy, length, cost, parents (window, MW), children (window, price, MW),
/// tied children (group, cost, legs (window, MW)).
pub type RawPart = (u64, usize, f64, Vec<(u32, f64)>, Vec<(u32, f64, f64)>, Vec<(i32, f64, Vec<(u32, f64)>)>);

impl Family {
    /// Some orders are for 0 MW and have no children. Taking them changes nothing.
    pub fn is_empty(&self) -> bool {
        self.parts.iter().flatten().all(|p| p.children.is_empty() && p.tied.iter().all(|t| t.legs.is_empty())
                                            && p.windows.iter().all(|w| w.mw == 0.0))
    }
}

impl Part {
    pub fn new(raw: RawPart) -> Self {
        let (busy, length, cost, parents, mut children, tied) = raw;
        let mut ids: Vec<u32> = parents.iter().map(|p| p.0).chain(children.iter().map(|c| c.0))
            .chain(tied.iter().flat_map(|t| t.2.iter().map(|l| l.0))).collect();
        ids.sort_unstable();
        ids.dedup();
        children.sort_by(|a, b| a.0.cmp(&b.0).then(a.1.total_cmp(&b.1)));
        let windows = ids.iter().map(|&w| Slot {
            window: w,
            mw: parents.iter().filter(|p| p.0 == w).map(|p| p.1).sum(),
            from: children.partition_point(|c| c.0 < w) as u32,
            to: children.partition_point(|c| c.0 <= w) as u32,
        }).collect();
        let at = |w: u32| ids.binary_search(&w).unwrap() as u32;
        Part {
            busy, length, cost, windows,
            children: children.iter().map(|c| (c.1, c.2)).collect(),
            tied: tied.into_iter().map(|(group, cost, legs)| Tied {
                group, cost, legs: legs.into_iter().map(|(w, mw)| (at(w), mw)).collect() }).collect(),
        }
    }

    #[inline]
    pub fn merit(&self, s: &Slot) -> &[(f64, f64)] {
        &self.children[s.from as usize..s.to as usize]
    }
}
