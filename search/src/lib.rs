//! Which baskets to accept: a local search for NESO's day-ahead ancillary service auction.
//! The rules are those of docs/formulation.md; the method is described in docs/heuristic.md.

pub mod book;
pub mod search;
pub mod state;
pub mod window;

#[cfg(feature = "python")]
mod python {
    use crate::book::{Family, Part, RawPart};
    use crate::search::{begin, run, undecided, Config};
    use crate::state::{Auction as Core, State};
    use crate::window::Window;
    use pyo3::exceptions::PyValueError;
    use pyo3::prelude::*;

    type Taken = (u32, usize, usize);
    /// Unit, bonus, minimum run, parts.
    type RawFamily = (u32, f64, usize, Vec<Option<RawPart>>);

    /// An order book. Families are numbered in the order they were given.
    #[pyclass(frozen)]
    struct Auction {
        core: Core,
        windows: Vec<Window>,
    }

    fn add(core: &mut Core, windows: usize, families: Vec<RawFamily>) -> PyResult<()> {
        for (unit, bonus, min_run, parts) in families {
            let ok = |p: &RawPart| p.0 != 0 && p.3.iter().map(|x| x.0).chain(p.4.iter().map(|x| x.0))
                .chain(p.5.iter().flat_map(|t| t.2.iter().map(|x| x.0))).all(|w| (w as usize) < windows);
            let ties: Vec<usize> = parts.iter().flatten().map(|p| p.5.len()).collect();
            if parts.is_empty() || parts.len() > 65535 || !parts.iter().flatten().all(ok)
                || (min_run == 0 && parts.len() != 1) || ties.windows(2).any(|t| t[0] != t[1]) {
                return Err(PyValueError::new_err(format!("family {} is malformed", core.families.len())));
            }
            let unit_list = core.units.get_mut(unit as usize).ok_or_else(|| PyValueError::new_err("unknown unit"))?;
            let family = Family { unit, bonus, min_run, parts: parts.into_iter().map(|p| p.map(Part::new)).collect() };
            if !family.is_empty() {
                unit_list.push(core.families.len() as u32);
            }
            core.families.push(family);
        }
        Ok(())
    }

    fn taken(s: &State) -> Vec<Taken> {
        let mut out: Vec<Taken> = s.chosen.iter().flatten().map(|c| (c.family, c.from as usize, c.to as usize)).collect();
        out.sort_unstable();
        out
    }

    /// MWh sold by each unit, with the hours of each window.
    fn sold(s: &State, hours: &[f64], units: &[u32]) -> Vec<f64> {
        let mut out: Vec<f64> = units.iter().map(|&u| s.chosen[u as usize].iter()
            .flat_map(|c| c.fixed.iter()).map(|&(w, mw)| mw * hours[w as usize]).sum()).collect();
        for (w, window) in s.windows.iter().enumerate() {
            for (u, mw) in window.taken() {
                if let Some(n) = units.iter().position(|&x| x == u) {
                    out[n] += mw * hours[w];
                }
            }
        }
        out
    }

    #[pymethods]
    impl Auction {
        /// `windows`: NESO's bids (GBP per MW for the window, MW) of each product and window.
        #[new]
        fn new(windows: Vec<Vec<(f64, f64)>>, units: usize, families: Vec<RawFamily>) -> PyResult<Self> {
            let mut core = Core { families: vec![], units: vec![vec![]; units] };
            add(&mut core, windows.len(), families)?;
            Ok(Auction { core, windows: windows.into_iter().map(Window::new).collect() })
        }

        /// A copy without the offers of some units, and with more units and families.
        fn edit(&self, remove: Vec<u32>, more_units: usize, families: Vec<RawFamily>) -> PyResult<Self> {
            let mut core = Core { families: self.core.families.clone(), units: self.core.units.clone() };
            for u in remove {
                core.units.get_mut(u as usize).ok_or_else(|| PyValueError::new_err("unknown unit"))?.clear();
            }
            core.units.extend((0..more_units).map(|_| vec![]));
            add(&mut core, self.windows.len(), families)?;
            Ok(Auction { core, windows: self.windows.clone() })
        }

        /// The `most` least decided families of a solution; with `units`, among their rivals.
        fn undecided(&self, start: Vec<Taken>, most: usize, units: Vec<u32>) -> PyResult<Vec<u32>> {
            self.check(&start)?;
            Ok(undecided(&self.core, &begin(&self.core, &self.windows, &start), &units).into_iter().take(most).map(|x| x.1).collect())
        }

        /// Search from `start` in several independent chains. For each: welfare, what the units in `focus`
        /// sell (MWh, with the `hours` of each window), and the families taken.
        #[allow(clippy::too_many_arguments, clippy::type_complexity)]
        fn search(&self, py: Python<'_>, start: Vec<Taken>, seed: u64, tries: usize, chains: usize, threads: usize,
                  heat: f64, focus: Vec<u32>, hours: Vec<f64>) -> PyResult<Vec<(f64, Vec<f64>, Vec<Taken>)>> {
            self.check(&start)?;
            if focus.iter().any(|&u| u as usize >= self.core.units.len()) || hours.len() != self.windows.len() {
                return Err(PyValueError::new_err("focus names an unknown unit, or hours does not match the windows"));
            }
            let cfg = Config { seed, tries, chains, threads, heat, focus };
            Ok(py.detach(|| run(&self.core, &begin(&self.core, &self.windows, &start), &cfg).iter()
                .map(|s| (s.welfare - s.cost, sold(s, &hours, &cfg.focus), taken(s))).collect()))
        }
    }

    impl Auction {
        fn check(&self, start: &[Taken]) -> PyResult<()> {
            let known = |s: &Taken| self.core.families.get(s.0 as usize)
                .is_some_and(|f| f.min_run == 0 || (s.1 < s.2 && s.2 <= f.parts.len()));
            if start.iter().all(known) { Ok(()) } else {
                Err(PyValueError::new_err("start names a family that is not in this auction"))
            }
        }
    }

    #[pymodule]
    fn eac_search(m: &Bound<'_, PyModule>) -> PyResult<()> {
        m.add_class::<Auction>()
    }
}
