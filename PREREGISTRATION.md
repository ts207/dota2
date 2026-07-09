# Dota 2 Paper Validation Preregistration

Created: 2026-07-09

This document defines the next validation window for the Dota 2 paper-trading
bot. Results before this preregistration are research-only pilot data and are
not promotion evidence.

## Validation Reset

The validation clock resets because the live game-state source, feature
surface, eligibility rules, and strategy set changed after the prior paper
window opened.

Old ledgers under `logs/paper_validation_*`, `logs/active_*`, and related
settled/position outputs may be used for debugging, power estimates, and
strategy discovery only. They must not be used as confirmatory evidence.

Executed on 2026-07-09: 26 pilot ledger directories were **moved** (not deleted)
to `logs/research_only/`, including the four the runtime loops write into
(`paper_validation_decisions_*_mom100nonneg`, its settled counterpart,
`paper_positions`, and `paper_exit_decisions_late_mom100_neg_bid70`). With the
ledger absent, `run_paper_log_loop` seeds its watermark from `frozen_at_ns`
rather than from row zero, so the new window begins at the freeze instant and no
pre-freeze row can enter a confirmatory ledger.

## Frozen Inputs

The validation window starts only after all of these are true:

- the Game Coordinator daemon is the primary live game-state source;
- `STEAM_API_KEY` is not required for live game-state collection;
- fresh `live_side_snapshots` rows carry `league_id`, `market_scope`, and
  `label_market_bucket` when applicable;
- the active model artifact manifest contains `frozen_at_ns`;
- paper logging refuses rows older than `frozen_at_ns` unless
  `--research-rescore` is used;
- any `--research-rescore` output is written under `research_only/`.

Active frozen artifact for this window:

- model version: `winprob_evfilter_paper_v1_mapequiv_ask20_50_e05_gt900_mom100nonneg`;
- artifact directory: `models/market_anchor/winprob_evfilter_paper_v1_mapequiv_ask20_50_e05_gt900_mom100nonneg`;
- `frozen_at_ns`: `1783602267647226149` (2026-07-09T13:04:27.647226Z);
- tower-state schema: `decoded_top_live_lane_towers_v1`.

`frozen_at_ns` was moved forward from `1783578585852307719` to the first live
snapshot that satisfies every condition in "Frozen Inputs" above — that is, the
first row written after the repaired live logger came up carrying `league_id`,
`market_scope`, `label_market_bucket`, and a decoded `tower_state`. Four rows
collected between the original freeze and that instant came from the pre-fix
process, carried a null `label_market_bucket`, and had already produced 40
decision rows; that ledger was moved to
`logs/research_only/prefix_contaminated/` rather than pooled into the window.

The re-freeze re-saved the existing fitted pipelines and did **not** refit them:
the coefficients of all three models are bit-identical across the re-save.

Window opens: **2026-07-09T13:04:27.647226Z**.

Any change to features, model artifacts, thresholds, strategy specs,
eligibility rules, market-binding rules, map-number derivation, or settlement
logic resets the validation clock again.

## Confirmatory Strategies

Only these strategies are promotable from this validation window:

1. `paper_winprob_logistic_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg`,
   refit under the capped momentum lookback; see "What changed in the artifact".
2. `paper_gettoplive_kill_mom_favorite_hold_v2`.

The winprob model must use the same tower-state representation in training and
live scoring:

- schema: `decoded_top_live_lane_towers_v1`;
- source: `building_state`;
- live feature parity check: `side_tower` is non-null and non-constant on fresh
  live-shaped rows where `building_state` is present.

## What Changed In The Artifact

`model_version` and `training_cutoff` are unchanged
(`2026-06-05T13:23:44.613+00:00`), and the feature list is identical, but the
fitted coefficients **did** move. The cause is the momentum lookback cap, not
the tower-state fix. Both are recorded here so the diff is not mistaken for an
undocumented retrain.

**Tower state: no retrain needed.** `decode_top_live_tower_state(building_state)`
reproduces the training data's real `tower_state` exactly on all 14,169 rows
where both fields are present (100.000%, zero differing bits). The decoded
schema is a lossless reconstruction of the trained one, not an approximation, so
turning the live feature on makes live *match* training rather than diverge from
it. Rows carrying `building_state` are a strict subset of rows carrying
`tower_state`, so the training set gains no rows and the decoder alone moves no
coefficient.

The tower-state fix is also not the explanation for the pilot window's
primary-strategy results. Re-scoring all 48,154 settled live snapshots with the
decoded feature moves `fair_prob` by at most 0.0037 and changes 2 of 3,202
primary-spec signals. `side_tower`'s standardized coefficient is -0.0219, 13th
of 16. The pilot's 5W/5L is n=10, not a corrupted feature.

**Momentum lookback cap: retrain required, and performed.** `add_time_delta`
previously widened its window without bound when snapshots were sparse, so
`side_kill_mom >= 1.0` could mean "a kill within the last 12 minutes" rather
than within 100 seconds. Capping the lookback at `2x` the nominal window changes
the *definition* of `side_mom_100`, `side_mom_300`, and `side_kill_mom` in the
training data as well as live, so the bundle was refit. The largest coefficient
moves are exactly those features:

| feature | old | new |
|---|---:|---:|
| `side_mom_300` | 0.0462 | -0.0151 |
| `side_nw` | 0.0530 | 0.0986 |
| `logit_market_price` | 1.2024 | 1.1893 |
| `side_kill_mom` | -0.0558 | -0.0639 |
| `side_mom_100` | 0.1578 | 0.1650 |

`side_mom_300` changes sign. Its magnitude is small either way, but this is a
genuine change of model, which is precisely why the validation clock resets and
why the pilot ledgers cannot be pooled with this window.

## Exploratory Strategies

The following are logged for information only and are not promotable from this
window:

- `paper_winprob_logistic_evfilter_mapequiv_ask20_50_e05_gt600_mom100nonneg_shadow`;
- `paper_gettoplive_kill_mom_favorite_hold_v1`;
- `paper_gettoplive_kill_mom_favorite_ask65_gt600_shadow_v1`;
- `paper_gettoplive_kill_mom_favorite_ask62_gt600_shadow_v1`;
- `paper_gettoplive_kill_mom_favorite_tiered_mom_shadow_v1`;
- `paper_gettoplive_kill_mom_benchmark_confirm_shadow_v1`;
- `paper_market_gettoplive_mapequiv_ask20_50`;
- `paper_market_only`.

Exploratory results may motivate a later preregistered window, but they cannot
be promoted based on this window.

## Promotion Gates

Each confirmatory strategy must pass all gates independently:

- at least 100 settled first-signal trades;
- at least 30 unique matches;
- positive total PnL after 2 cent entry slippage;
- average realized ask below the one-sided Wilson lower bound for win rate;
- Wilson lower bound uses 97.5% one-sided confidence because two confirmatory
  strategies are tested;
- no single match contributes more than 25% of total positive PnL;
- no league or market bucket concentration violates the limits in `goal.md`;
- no unresolved settlement, map-number, or market-binding bug materially affects
  any confirmatory trade.

Control and exploratory strategies are reported beside confirmatory strategies
but do not affect promotion.

## Stopping Rule

Do not promote on interim looks.

The validation window closes for a confirmatory strategy only after both of
these are true:

- the strategy has at least 100 settled first-signal trades;
- the strategy has at least 30 unique settled matches.

If a fixed calendar review is desired, it must be later than the point where
both sample-size criteria are met.

## Data And Reporting Rules

Use first signal per strategy and canonical exposure. Repeated snapshots after
the first signal do not count as additional trades.

Report at minimum:

- strategy-level first-signal metrics;
- global non-control first-signal metrics;
- Wilson lower bound and average ask;
- PnL with 0, 1, and 2 cent entry slippage;
- match, league, market-scope, and market-bucket concentration;
- pending/unsettled trades;
- data completeness for `league_id`, `market_scope`, `label_market_bucket`,
  `side_tower`, `side_rax`, `side_mom_100`, and `side_kill_mom`;
- any rejected rows caused by missing map number, impossible game number,
  missing team names, stale source, or settlement ambiguity.

## Known Pre-Window Caveats

Prior pilot data had these blockers:

- live game-state collection went blind after 2026-07-07;
- `side_tower` was null in every old live decision row;
- `label_market_bucket` was null in every old decision row;
- old forward-paper windows were scored over data predating the frozen config.

Those issues must be fixed or explicitly excluded before fresh validation rows
are considered confirmatory.

Two suspicions raised during the audit were investigated and **dismissed**:

- `current_game_number = 4` (match `8863091025`) is not an impossible game
  number. `OG vs Grind Back` is a Bo5, and `Dota 2: OG vs Grind Back - Game 4
  Winner` is a legitimate explicit map-winner market. It binds as
  `map_winner_explicit` and settles on the map winner, which is correct. The
  primary model's single profitable pilot trade is sound.
- Rows with an empty `current_game_number` (4 markets, 608 rows) and rows with a
  null `market_scope` (16,528 rows) all predate `2026-06-23T14:18:36Z`, when
  market-scope classification landed. Zero such rows exist after that instant.

Both belong to the pilot window being retired and neither indicates a live bug.
