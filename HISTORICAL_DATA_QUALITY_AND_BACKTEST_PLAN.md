# Historical Data Quality And Backtestable Dataset Plan

> **ARCHIVAL PLAN.** Retained for provenance of the void historical timing
> path. Current work is governed by `NEXT_STEPS.md` and the frozen validation
> artifacts under `validation/`.

Date: 2026-07-10

## Goal

Build a historical dataset that is safe to backtest, with explicit data quality
evidence for every join, timestamp, feature, market label, and outcome used by
the strategy research.

The plan has two tracks:

1. **Build now:** a research-only, coarse historical backtest dataset using a
   conservative fixed lag from OpenDota `start_time`.
2. **Build only if new source is found:** an exact 100-second historical
   kill-momentum dataset using a true non-price, per-map wall-clock horn
   timestamp.

The current exact 100-second historical test remains **VOID** until track 2 is
possible.

## Non-Negotiable Rules

- Do not use Polymarket prices to infer per-match game timing and then test
  whether game events beat Polymarket prices.
- Do not use OpenDota `start_time` as map horn.
- Do not cite `logs/research_only/historical/snapshots.parquet` as evidence for
  or against the exact 100-second rule.
- Do not pool pre-reset/pilot ledgers with the active live validation window.
- Every generated backtest dataset must include a manifest with source hashes,
  timing assumptions, filters, and known limitations.

## Phase 0: Freeze Current Evidence

Deliverables:

- Keep `DATA_STATUS_AND_BACKTESTABILITY.md` as the current quality baseline.
- Keep `HISTORICAL_KILL_MOMENTUM_VERDICT.md` as the admissibility rule.
- Archive all generated reports under `logs/research_only/historical/`.
- Record checksums for:
  - `joined_markets.parquet`
  - `pro_matches.parquet`
  - `gamma_markets.parquet`
  - price JSON directories
  - match detail JSON directory
  - every produced backtest dataset

Acceptance criteria:

- Re-running status/profile scripts produces the same row counts or records the
  reason for drift.
- Void scripts still fail closed.

## Phase 1: Data Inventory And Source Contracts

Inventory these sources:

| source | current path | grain | current use |
|---|---|---|---|
| Gamma markets | `logs/research_only/historical/gamma_markets.parquet` | market | market catalog, event labels, tokens |
| OpenDota pro matches | `logs/research_only/historical/pro_matches.parquet` | match | match/team/series catalog |
| Joined markets | `logs/research_only/historical/joined_markets.parquet` | match-market | market/match binding |
| Match details | `logs/research_only/historical/match_details/*.json` | match | kills, gold, result, duration |
| Polymarket prices | `logs/research_only/historical/prices_v2/*.json` | token-time | historical single-price series |
| Live paper rows | `logs/live_side_snapshots` | side-snapshot | confirmatory forward validation |

Required source contract checks:

- File existence and parseability.
- Row count and distinct key count.
- Required columns present.
- Null rates for required fields.
- Duplicate primary keys:
  - Gamma: `market_id`
  - OpenDota pro matches: `match_id`
  - Joined markets: `match_id`, `market_id`, `token_a`, `token_b`
  - Backtest snapshots: intended grain columns
- Date ranges and timezone assumptions.
- Source update/fetch timestamp where available.

Acceptance criteria:

- A generated `logs/research_only/historical/data_inventory.json`.
- A generated `logs/research_only/historical/data_quality_summary.md`.
- Any unreadable file, missing required column, or duplicate primary key is
  classified as blocker/high/medium/low.

## Phase 2: Join Quality Audit

Audit the Polymarket-to-match join.

Checks:

- Team-name binding:
  - normalized exact match rate;
  - fuzzy/token fallback rate;
  - ambiguous match candidates dropped;
  - examples of rejected ambiguous joins.
- Game-number binding:
  - market question must match explicit `Game N Winner`;
  - match must be the Nth map inside OpenDota series order;
  - Game 4+ requires known series context.
- Temporal join:
  - market event timestamp within allowed window of match catalog time;
  - distribution of `market_ts - OpenDota start_time`;
  - outliers reviewed.
- Token/outcome mapping:
  - exactly two tokens;
  - exactly two outcomes;
  - radiant/dire side mapping resolvable;
  - no duplicate token use across distinct match joins unless expected.

Deliverables:

- `logs/research_only/historical/join_quality_report.md`
- `logs/research_only/historical/join_rejects.parquet`
- `logs/research_only/historical/join_quality_metrics.json`

Acceptance criteria:

- Joined rows have 0 duplicate `match_id`.
- Joined rows have 0 null tokens/outcomes/teams/game numbers.
- Ambiguous joins are dropped, never guessed.
- A sample of at least 50 joins is manually inspectable in a report table.

## Phase 3: Timing Quality Audit

Use and extend:

- `research/audit_historical_match_timing.py`
- `logs/research_only/historical/timing_audit/report.md`

Checks:

- `winner_price_at_start_plus_duration` distribution.
- winner crossing lag after nominal end for thresholds 0.90, 0.95, 0.99.
- `Gamma game_start_time` uniqueness within multi-map events.
- `STRATZ endDateTime - durationSeconds` independence if STRATZ is retried.
- Price tick coverage around fixed offsets.
- Sensitivity of eligible sample size under offsets:
  - 900s
  - 1200s
  - 1500s
  - 1800s
  - 2100s
  - 2400s

Acceptance criteria for exact 100-second historical backtest:

- A source provides true per-map wall-clock horn timestamp.
- Timestamp source is independent of Polymarket price.
- Timestamp is not derived from `start + duration`.
- Timestamp can be validated on a sample of matches without using price outcome.
- Expected alignment error is less than 30 seconds.

If those criteria are not met:

- Exact 100-second historical backtest remains unavailable.
- Only coarse fixed-lag datasets may be produced.

## Phase 4: Match Detail Quality Audit

Audit match details before feature generation.

Checks:

- JSON parse success.
- Required keys:
  - `match_id`
  - `start_time`
  - `duration`
  - `radiant_win`
  - `kills_log`
  - `radiant_gold_adv`
- Duration validity:
  - positive duration;
  - reasonable range;
  - no missing or zero-duration matches in backtest set.
- Kill log validity:
  - kill times within `[0, duration]`;
  - sorted or sortable;
  - radiant flag valid boolean;
  - final reconstructed score compared to known team scores when available.
- Gold series validity:
  - length roughly matches duration minutes;
  - values numeric;
  - outlier ranges flagged.

Deliverables:

- `logs/research_only/historical/match_detail_quality_report.md`
- `logs/research_only/historical/match_detail_rejects.parquet`

Acceptance criteria:

- Coarse backtest input has 0 missing `duration`, `radiant_win`, or `kills_log`.
- Any match with invalid kill timing is excluded and counted.
- Any match with ambiguous side mapping is excluded and counted.

## Phase 5: Price Series Quality Audit

Audit `prices-history` limitations explicitly.

Checks:

- price JSON parse success.
- both token histories present.
- timestamps monotonic after sort.
- prices numeric and in `[0, 1]`.
- duplicate token timestamps:
  - dedupe rule documented, preferably keep last observation per timestamp.
- coverage:
  - first tick relative to OpenDota `start_time`;
  - last tick relative to nominal end;
  - gaps greater than 180s;
  - number of ticks per leg.
- token complement sanity:
  - where both legs have nearby ticks, `price_a + price_b` near 1.

Important limitation:

- `prices-history` is not executable market data. It has no bid, ask, spread,
  size, queue position, or slippage. Historical outputs may report matched
  win-rate contrasts and pseudo-edge only, not executable PnL.

Deliverables:

- `logs/research_only/historical/price_quality_report.md`
- `logs/research_only/historical/price_quality_metrics.json`
- `logs/research_only/historical/price_rejects.parquet`

Acceptance criteria:

- Every included row has valid price in configured ask band.
- Every excluded match has a reason code.
- No report labels pseudo-edge as executable PnL.

## Phase 6: Build Backtestable Historical Dataset V1

Dataset name:

- `historical_coarse_kill_dominance_v1`

Script:

- `research/backtest_coarse_kill_dominance.py`

Recommended default:

- fixed offset: 1800s after OpenDota `start_time`
- feature time: `price_timestamp - OpenDota start_time - fixed_offset`
- kill window: trailing 600s
- min feature game time: 600s
- ask band: [0.50, 0.80]
- signal: side kills minus opponent kills in window >= 1

Output paths:

- `logs/research_only/historical/coarse_kill_dominance/snapshots.parquet`
- `logs/research_only/historical/coarse_kill_dominance/first_signal_by_exposure.parquet`
- `logs/research_only/historical/coarse_kill_dominance/first_control_by_exposure.parquet`
- `logs/research_only/historical/coarse_kill_dominance/summary.csv`
- `logs/research_only/historical/coarse_kill_dominance/metadata.json`
- `logs/research_only/historical/coarse_kill_dominance/report.md`

Dataset grain:

- Snapshot grain: one row per `(match_id, token leg, price timestamp)`.
- First-signal grain: one first signal per `(match_id, token leg)`.
- First-control grain: one first control observation per `(match_id, token leg)`.

Required columns:

- `match_id`
- `leg`
- `side_is_radiant`
- `wall_time`
- `day`
- `opendota_start_time`
- `duration`
- `feature_game_time_sec`
- `historical_price`
- `side_kills_window`
- `opp_kills_window`
- `side_kill_dominance`
- `signal`
- `settled_win`
- `leagueid`
- `game_number`

Acceptance criteria:

- 0 duplicate rows at snapshot grain.
- 0 duplicate rows at first-signal grain.
- 0 nulls in required columns.
- Every `feature_game_time_sec` is between configured minimum and duration.
- Every `historical_price` is in configured ask band.
- Every output has matching manifest metadata.
- Report states clearly: research-only, not executable PnL, not exact 100s.

## Phase 7: Sensitivity And Robustness

Run coarse dataset under multiple fixed offsets:

```bash
for o in 900 1200 1500 1800 2100 2400; do
  .venv/bin/python research/backtest_coarse_kill_dominance.py \
    --horn-offset-sec "$o" \
    --bootstrap-draws 4000 \
    --out-dir "logs/research_only/historical/coarse_kill_dominance_offset_${o}"
done
```

Report:

- eligible snapshots;
- eligible matches;
- signal/control counts;
- first-signal pseudo-trades;
- matched win-rate difference;
- day-clustered lower bound;
- result by league;
- result by month;
- result by game number;
- result by ask decile.

Acceptance criteria:

- Main conclusion does not depend entirely on 900s offset.
- 1800s remains the default conservative timing unless a better non-price source
  is found.
- Any offset with suspiciously large effect is treated as diagnostic, not proof.

## Phase 8: Build Exact Historical Dataset Only If Horn Source Exists

Required new source:

- true per-map wall-clock horn timestamp, independent of Polymarket price.

Potential candidates:

- Valve/Steam endpoint with real per-map horn or live start event;
- tournament replay metadata with exact horn wall clock;
- trusted broadcast/event logs with map horn timestamp;
- parsed replay file plus independent wall-clock replay start metadata.

Build rules:

- `game_time = price_timestamp - true_horn_timestamp`
- use actual 100s trailing kill window;
- do not use price to estimate horn;
- do not tune offset after seeing outcome;
- freeze dataset before running H1/H2;
- include source quality report and timestamp error estimate.

Acceptance criteria:

- timestamp error expected < 30s;
- at least 95% of included matches pass timing validation;
- H1/H2 run exactly once after freeze;
- result can be labelled historical confirmatory only if preregistered before
  looking at outcomes from the corrected dataset.

If no source meets the criteria, do not build this dataset.

## Phase 9: Automated Tests

Add tests for:

- exact historical scripts fail closed;
- coarse output schema matches expected columns;
- no duplicate snapshot grain;
- no duplicate first-signal grain;
- no null required fields in coarse outputs;
- price range in `[0, 1]`;
- configured ask band enforced;
- `feature_game_time_sec <= duration`;
- generated report includes "research-only";
- no confirmatory report reads from `logs/research_only/`;
- active live target rows have non-null `league_id`, `market_scope`,
  `label_market_bucket`, `game_time_sec`, and usable ask before eligibility.

Suggested test file:

- `tests/test_historical_backtest_data_quality.py`

## Phase 10: Position Settlement Fix

Current issue:

- `logs/paper_positions` has entries but position-level settlement/PnL fields
  are null.
- Settled decision rows exist separately.

Fix:

- trace settlement writer from settled decisions to positions;
- update position rows or produce a settled position projection;
- assert every closed/settled decision can map to its position by
  `decision_id` or `position_id`;
- add a report comparing:
  - decision-level settled PnL;
  - position-level settled PnL;
  - unmatched decisions;
  - unmatched positions.

Acceptance criteria:

- active positions have populated settlement fields once outcomes are known;
- no duplicate settlement per position;
- PnL conventions match across decision and position reports.

## Final Deliverables

Minimum useful deliverables:

1. `DATA_STATUS_AND_BACKTESTABILITY.md`
2. `HISTORICAL_KILL_MOMENTUM_VERDICT.md`
3. `logs/research_only/historical/data_quality_summary.md`
4. `logs/research_only/historical/join_quality_report.md`
5. `logs/research_only/historical/match_detail_quality_report.md`
6. `logs/research_only/historical/price_quality_report.md`
7. `logs/research_only/historical/timing_audit/report.md`
8. `logs/research_only/historical/coarse_kill_dominance/report.md`
9. `tests/test_historical_backtest_data_quality.py`

Decision rule:

- Promote nothing from historical data alone.
- Use historical coarse results to decide whether live validation is worth
  continuing.
- Use only post-reset live paper data for confirmatory promotion.
