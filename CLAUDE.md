# CLAUDE.md

Instructions for Claude when working in this repository.

## What this is

A Python replica of NESO's day-ahead ancillary service auction (EAC): a clearing engine, NESO's published auctions as test data, and what-if runs with your own offers. Read `README.md` and `docs/` before non-trivial changes.

## Golden rules

- **Three separate parts.** `src/eac/engine/` clears a request and knows nothing else: no files, no network, no dates looked up. `src/eac/data/` downloads and converts NESO's rows. `src/eac/simulate/` edits auctions and compares runs. The engine never imports the other two.
- **JSON in, JSON out.** The contract is `engine/schema.py` and `docs/protocol.md`. Change it only with a version bump and the docs.
- **NESO's results are the judge.** A rule goes in because NESO's documents say so or because its published prices never break it, and `docs/market-rules.md` says which. Never fit a rule to one day: check it on auctions that were not used to find it.
- **Golden auctions are frozen.** Never edit files in `tests/golden/`. Loosen an expectation in `tests/test_golden.py` only with the reason next to it.
- **What-if runs compare our run with our run**, never with NESO's published result.
- **No look-ahead.** NESO publishes buy orders and other units' offers after the auction. A strategy must not read them for the day it bids on.
- **Few dependencies:** highspy, numpy, pydantic. Ask before adding one.

## Build and test

```sh
uv sync
uv run pytest                                  # after any change
uv run pytest -m slow                          # after changes to volumes.py or clear.py
uv run eac replay 2026-09-01 --to 2026-09-30   # after changes to prices.py, result.py or convert.py
```

Report before and after figures when a change touches the engine.

## Docs

When a change touches logic, **propose the matching docs update** and add it to the same PR once agreed: `market-rules.md` for rules, `engine.md` for the method, `protocol.md` for the format, `data.md` for NESO's files, `replication.md` for results.

## Git workflow

- **Never commit directly to `main`.** Make every change on a new branch and open a pull request.
- **Always ask for explicit confirmation before merging into `main`**, even when tests pass.
- Don't commit downloaded auctions (`data/`) or plans (`plans/`): both are git-ignored.
- One logical change per commit, imperative subject line. Say in the PR which tests were run and their results.
