# Data Status, Quality, And Backtestability

> **ARCHIVAL BASELINE.** This July 10 snapshot predates the failed-family
> decision and does not describe current authorization. Current status is
> `RESEARCH_ONLY`; use `validation/strategy_family_registry_v1.json` and
> `NEXT_STEPS.md` for active state.

> **JULY 26 CERTIFICATION UPDATE.** The original clean/pattern captures are now
> immutable inputs, not direct analysis tables. Use
> `certified_research_dataset_v1.zip`: it contains 1,904 certified historical
> taker rows across 70 matches and 38,231 canonical pattern rows across 292
> matches, plus complete rejection ledgers and content hashes. This does not
> change maker readiness; retained maker-grade map count remains zero.

Date: 2026-07-10

## Executive Status

| dataset | status | backtestable use | quality verdict |
|---|---|---|---|
| Live paper validation window | ACTIVE | Confirmatory forward paper only | Good post-reset, underpowered |
| Historical exact 100s kill-momentum snapshots | VOID | Not admissible | Structurally clean, semantically contaminated by timing lookahead |
| Historical coarse kill-dominance backtest | USABLE, research-only | Coarse plausibility sanity check | Good enough for broad lagged checks |
| Clean executable backtest dataset | USABLE, research-only | Historical model/rule discovery and diagnostics | Good for executable-style historical research, not current confirmation |
| Pattern discovery dataset | USABLE, research-only | State/outcome discovery only | Good for pattern mining, not ROI proof |
| Pre-reset/pilot paper ledgers | RETIRED | Debug/power estimates only | Not promotion evidence |

## Active Live / Paper Data

Validation reset timestamp:

- `frozen_at_ns`: `1783605616956095154`
- UTC: `2026-07-09T14:00:16.956095154Z`
- active model artifact:
  `models/market_anchor/winprob_evfilter_paper_v1_mapequiv_ask20_50_e05_gt900_mom100nonneg`

Post-reset live snapshot status:

| source | rows | matches | time span | key quality |
|---|---:|---:|---|---|
| `logs/live_side_snapshots` | 6,724 | 5 | 2026-07-09 14:00:16Z to 17:21:07Z | `market_scope` 100% populated, `league_id` 100% populated, `game_time_sec` 100% populated |
| `logs/live_settled_side_snapshots` | 6,684 | 5 | 2026-07-09 14:00:16Z to 17:20:02Z | 5,998 rows settled, 10.3% unsettled |
| `logs/paper_validation_decisions_*` | 66,840 | 5 | 2026-07-09 14:00:16Z to 17:20:02Z | 10 strategies logged evenly |
| `logs/paper_positions` | 548 | 5 | 2026-07-09 14:15:05Z to 17:14:28Z | entries exist, settlement fields still null |

Important live quality notes:

- Post-reset `market_scope` is clean: `map_winner_explicit` and
  `non_target_market` only.
- `label_market_bucket` is null only on non-target rows. Target rows are
  `MAP_WINNER`.
- `league_id` is fully populated post-reset.
- `game_time_sec` is fully populated post-reset.
- `book_best_ask` is missing on about 10.5% of post-reset live rows; that is
  acceptable if strategy eligibility requires an ask.
- Active paper positions are not settled yet in `logs/paper_positions`; settled
  decision rows exist separately. Position-level PnL is therefore not ready as a
  final confirmatory metric.

Backtestability:

- Confirmatory: **yes, but only forward paper from the reset timestamp**.
- Current weakness: sample size is tiny: 5 matches, 548 positions across all
  strategies, only 36 positions for `paper_gettoplive_kill_mom_favorite_hold_v2`.
- Do not promote from this yet. Continue collection until the preregistered
  gates are met.

## Historical Cache

Historical cache coverage:

| component | count |
|---|---:|
| joined Polymarket/OpenDota markets | 2,411 |
| match-detail JSON files | 2,406 |
| original price JSON files | 2,411 |
| `prices_v2` JSON files | 2,043 |
| Gamma markets | 59,782 |
| OpenDota pro matches | 24,128 |

Joined historical market quality:

- Rows: 2,411.
- Unique `match_id`: 2,411.
- Duplicate `match_id`: 0.
- Null rate for `match_id`, `start_time`, `duration`, teams, outcome, league,
  game number and tokens: 0%.
- Span: 2025-11-08 to 2026-06-17 UTC.

Structural quality is good. The blocker is not missing rows or duplicate joins;
the blocker is time semantics.

## Historical Timing Quality

Timing audit output:

- `logs/research_only/historical/timing_audit/report.md`
- `logs/research_only/historical/timing_audit/match_timing.csv`

Core timing evidence:

| check | result |
|---|---:|
| audited joined rows | 2,378 |
| median first price tick minus OpenDota `start_time` | -276s |
| median winner price at `start_time + duration` | 0.70 |
| winners >= 0.95 at `start_time + duration` | 5.6% |
| winners >= 0.99 at `start_time + duration` | 0.8% |
| median winner >= 0.99 lag after nominal end | 956s |
| multi-map Gamma events sharing one `game_start_time` | 96.3% |

Verdict:

- OpenDota `start_time` is not clean map-horn time.
- Gamma `game_start_time` is usually series-level, not map-level horn time.
- STRATZ end time was derived from start plus duration, not an independent horn.
- Exact per-match 100-second historical alignment is not supported.

## Void Historical 100s Dataset

File:

- `logs/research_only/historical/snapshots.parquet`

Profile:

- Rows: 141,176.
- Matches: 2,371.
- Duplicate grain (`match_id`, `leg`, `game_time_sec`): 0.
- `book_best_ask` null rate: 0%.
- `side_kill_mom` null rate: 6.83%.

Quality verdict:

- Structurally clean.
- Analytically **void** because `game_time_sec` was computed from
  `price_timestamp - OpenDota start_time`.
- It matched earlier prices against future game-clock features.

Backtestability:

- Exact 100-second rule: **not backtestable from this dataset**.
- Do not use the `+0.1923` H1 result.
- Scripts now fail closed:
  - `research/build_historical_dataset.py`
  - `research/test_kill_mom_historical.py`

## Coarse Historical Backtest

Script:

- `research/backtest_coarse_kill_dominance.py`

Default output:

- `logs/research_only/historical/coarse_kill_dominance/report.md`

Default configuration:

- Fixed offset: 1800s after OpenDota `start_time`.
- Feature: trailing 600s kill dominance.
- Signal: side kills minus opponent kills >= 1.
- Ask band: [0.50, 0.80].

Default result:

| metric | result |
|---|---:|
| eligible snapshots | 18,588 |
| matches | 1,467 |
| days | 181 |
| matched win-rate difference | +0.0501 |
| 97.5% day-clustered lower bound | +0.0153 |
| P(diff <= 0) | 0.0020 |
| first-signal pseudo-trades | 1,630 |
| first-signal win rate | 66.2% |
| first-signal avg price | 0.6362 |
| first-signal pseudo-edge | +0.0258 |

Fixed-offset sensitivity:

| offset | matched diff | 97.5% lower bound |
|---:|---:|---:|
| 900s | +0.1363 | +0.1076 |
| 1200s | +0.0764 | +0.0480 |
| 1500s | +0.0631 | +0.0315 |
| 1800s | +0.0554 | +0.0195 |
| 2100s | +0.0666 | +0.0277 |

Backtestability:

- Broad kill dominance: **yes, research-only**.
- Exact live 100-second rule: **no**.
- Historical executable PnL: **no**, because `prices-history` has no bid, ask,
  size, or executable snapshot.

## Clean Executable Backtest Dataset

Files:

- `datasets/clean_executable_backtest_dataset/clean_backtest_side_snapshots.parquet`
- `datasets/clean_executable_backtest_dataset/clean_markets.parquet`
- `datasets/clean_executable_backtest_dataset/clean_outcomes.parquet`

Profile:

- Side snapshots: 34,317 rows.
- Matches: 135.
- Time span: 2026-05-26 to 2026-06-05 UTC.
- `match_id`, `label_market_bucket`, `book_best_ask`, `settled_win` null rate:
  0%.
- `game_time_sec` null rate: 0.18%.
- Market buckets:
  - `MAP_WINNER`: 26,517 rows.
  - `MATCH_WINNER_BO1`: 4,026 rows.
  - `MATCH_WINNER_GAME3_PROXY`: 3,774 rows.

Quality verdict:

- Good for research and model diagnostics.
- Not a confirmatory validation set for the current live strategy because it
  predates the GC/logger fixes, strategy reset, and preregistered window.

Backtestability:

- Historical executable-style research: **yes**.
- Confirmatory promotion: **no**.
- Exact 100-second current rule: **not enough**, because it is not the same
  repaired live collection path and not the post-reset window.

## Pattern Discovery Dataset

Files:

- `datasets/pattern_discovery_dataset/pattern_snapshots_clean.parquet`

Profile:

- Rows: 42,873.
- Matches: 289.
- Time span: 2026-05-15 to 2026-06-05 UTC.
- `match_id` null rate: 0%.
- `game_time_sec` null rate: 0.27%.
- `tower_state` null rate: 33.67%.
- `building_state` null rate: 60.16%.

Quality verdict:

- Acceptable for broad state/outcome pattern discovery.
- Not acceptable for executable ROI claims.

Backtestability:

- Pattern discovery: **yes**.
- Trade/PnL backtest: **no**.
- Confirmation: **no**.

## Issues And Severity

| severity | issue | impact | fix/status |
|---|---|---|---|
| Critical | Historical exact 100s timing lookahead | Void exact historical H1/H2 | Guarded scripts, verdict documented |
| High | No true historical map-horn timestamp | Exact 100s historical backtest unavailable | Need non-price horn source |
| High | Active live sample is tiny | Cannot promote yet | Keep live paper running |
| Medium | Active positions unsettled in position ledger | Position-level PnL not final | Use settled decisions or fix position settlement propagation |
| Medium | Historical price data lacks book/spread/size | No executable historical PnL | Only matched contrasts/pseudo-edge |
| Medium | Pre-reset ledgers contaminated/retired | Could inflate results if pooled | Kept under `logs/research_only/` |
| Low | Some live rows are non-target markets | Null bucket expected | Filter target market scopes |

## Backtestability Matrix

| question | dataset to use | status |
|---|---|---|
| Does the exact live 100s rule work? | Post-reset live paper only | Backtest not available; forward validation only |
| Is broad kill dominance historically plausible? | Coarse historical fixed-lag backtest | Backtestable, research-only |
| Can we claim historical executable PnL? | None from `prices-history` | Not backtestable |
| Can we discover candidate rules? | Pattern + clean executable datasets | Yes, research-only |
| Can we train/debug market-anchored models? | Clean executable dataset | Yes, research-only |
| Can we promote a strategy now? | Active live paper positions after gates | Not yet |

## Required Next Fixes

1. Keep the live paper logger running until at least the preregistered sample
   gates are met.
2. Fix or verify propagation from settled decisions into `logs/paper_positions`
   so position-level PnL is populated.
3. Add automated checks:
   - post-reset rows must have `league_id`;
   - target rows must have `label_market_bucket`;
   - target rows must have non-null `book_best_ask` before eligibility;
   - exact historical scripts must fail closed;
   - no confirmatory report may read from `logs/research_only/`.
4. If an exact historical 100s backtest is still required, acquire a true
   non-price, per-map wall-clock horn timestamp. Without that, it is not
   analytically valid.
