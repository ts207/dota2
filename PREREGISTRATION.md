# Dota 2 Paper Validation Preregistration

> **SUPERSEDED — RESEARCH ONLY.** The registered kill-momentum family failed
> historical and development promotion. This document authorizes no current
> validation epoch, position, or live order. Maker research is governed by the
> content-addressed `stable_state_discount_maker_v1` research contract.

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

Window opens: **2026-07-09T14:00:16.956095Z** (reset from 13:04:27 after the
even-length-series binding fix; see "Clock resets").

Any change to features, model artifacts, thresholds, strategy specs,
eligibility rules, market-binding rules, map-number derivation, or settlement
logic resets the validation clock again.

## Confirmatory Strategies

Only this strategy is promotable from this validation window:

1. `paper_gettoplive_kill_mom_favorite_hold_v2`.

**`winprob_logistic_evfilter` is demoted to exploratory.** It does not beat the
price it is anchored to. On 20,116 settled live snapshots across 49 matches:

| predictor | Brier | AUC |
|---|---:|---:|
| `market_prob` (the ask) | 0.1590 | 0.852 |
| model `fair_prob` | 0.1586 | 0.854 |

The exposure-clustered bootstrap of the Brier difference is
`+0.0000, 95% CI [-0.0127, +0.0113]`. Its standardized coefficient on
`logit_market_price` is 1.20 while every game-state feature is below 0.30: it
has learned to restate the ask. Its `gt900` filter loses money in-sample on the
window it was chosen on (win 0.500 -> 0.429, pnl +0.33 -> -0.75). It is logged
and reported, never promoted.

This is not caused by a stale feed. The GC's `game_time` advances at slope
1.0004 in wall clock, and market price changes lead our state changes by
**60s**, not 900s (see "Feed freshness").

## Controls

`paper_market_only` is **retired as a control.** It buys at ask ~0.30 while the
confirmatory rule buys at 0.50-0.80, and it traded 0.79-0.91 of the same map
exposures (Jaccard). It cannot falsify anything the rule claims.

The control is now **price-matched**: the same eligibility gates, the same ask
band `[0.50, 0.80]`, the same `max_source_update_age_sec = 5.0`, and no
`side_kill_mom` condition. The confirmatory claim is the *difference* between
the two arms, not the level of either.

Pilot (research-only, 6 days, first signal per exposure):

| arm | trades | win | avg ask | edge |
|---|---:|---:|---:|---:|
| any favourite (price-matched control) | 62 | 0.565 | 0.605 | -0.041 |
| `side_kill_mom >= 1` | 31 | 0.710 | 0.611 | **+0.099** |
| `side_kill_mom < 1` | 56 | 0.554 | 0.612 | -0.063 |

Buying favourites blindly loses. The kill condition separates by +0.156, day-
clustered 95% CI `[-0.134, +0.338]`, `P(<=0) = 0.114`. Underpowered: the unit of
inference is the **day** (6), not the trade (31).

## Historical Kill-Momentum Status

The exact historical test of the 100-second kill-momentum rule is **VOID**. It
is not positive evidence and not negative evidence.

The withdrawn test compared Polymarket price at wall-clock time `T` against Dota
features indexed by `price_timestamp - OpenDota start_time`. That alignment is
contaminated because OpenDota `start_time` appears to be draft/lobby time, while
`kills_log`, `radiant_gold_adv`, and `duration` are on actual game clock. The
script therefore matched earlier market prices against later in-game state.
That is lookahead.

The reported H1 result (`+0.1923`, 97.5% one-sided lower bound `+0.1795`,
`P(<=0)=0.0000`) is fake. It was voided because sanity checks were impossible
to reconcile with a liquid market: the ahead-on-net-worth tertile won roughly
93% while priced around 0.65. The run proved timing contamination, not an edge.

STRATZ did not rescue the test. The proposed horn estimate,
`endDateTime - durationSeconds`, was not independent: STRATZ returned
`endDateTime = startDateTime + durationSeconds`, making it a derived field from
the same start-time family.

Do **not** estimate per-match draft offset from Polymarket prices and then test
whether game events beat those prices. That uses price to align the feature
clock and then reuses price as the benchmark, which is circular in the direction
that manufactures an edge.

No result from `logs/research_only/historical/` may be cited for or against the
100-second kill-momentum rule. A fixed exact historical test is allowed only if
a true, non-price, wall-clock game-horn timestamp becomes available.

The live validation window is unaffected. It reads `game_time` from the live GC
snapshot itself and does not rely on OpenDota historical `start_time`. The live
paper window remains the sole confirmatory path for
`paper_gettoplive_kill_mom_favorite_hold_v2`.

The only salvageable historical work is a weaker, explicitly research-only
sanity check: use a broad kill-dominance window such as 10 minutes, add a large
safety lag, and test whether broad kill dominance predicts wins beyond price. A
pass would only make the broad idea plausible. A failure across a large sample
would be negative context for the live rule, but still would not be the exact
100-second test.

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
- no single league or market bucket contributes more than 25% of total
  positive PnL (same ceiling as the single-match rule above; this used to
  point at `goal.md`, which never defined a number and is now removed as
  stale);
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

## Feed Freshness

The GC's `top_source_tv_games` feed is **not** broadcast-delayed.
`CSourceTVGameSmall.delay = 900` on every row ever logged; it is the SourceTV
*video* delay for spectator clients, not the staleness of this metadata.

- `game_time` advances at slope 1.0004 against wall clock.
- Cross-correlating market price changes against our game-state changes over 50
  matches and 39,677 snapshots peaks at lag **-60s** (r=0.102), tied with lag 0
  (r=0.095). The -900s bucket sits at 0.052, the noise floor.
- The gap between our implied horn and OpenDota's `start_time` is *variable*
  (mean 890s, sd 178s, range 614-1797s). A fixed delay would be a spike at 900.
  That gap is pre-game: OpenDota's `start_time` is match creation, not the horn.

What is real: the GC refreshes each game's state every ~47s (median, p90 67s),
so our state is stale by up to one refresh interval. That is the -60s peak.

The GC holds undelayed state (the game server pushes
`k_EMsgServerToGCRealtimeStats`) but no `ClientToGC` message requests it.
`GetRealtimeStats` is the only client-facing route and needs a Steam Web API
key. See `research/measure_feed_delay.py`.

## Clock Resets

| reset at | reason |
|---|---|
| 2026-07-09T13:04:27.647226Z | first snapshot carrying `league_id`, `market_scope`, `label_market_bucket`, decoded `tower_state` |
| 2026-07-09T14:00:16.956095Z | even-length series no longer bound as decider-equivalent |
| 2026-07-21T08:48:45.319694Z | unauthorized sizing/spec changes to the frozen config during the Jul 9 window; see "Amendment, 2026-07-21" |
| 2026-07-21T09:33:31.311447Z | deliberate: added `paper_market_momentum_logistic_mapequiv_ask20_50_e05_gt600_shadow_v1` as a live shadow (see "Amendment, 2026-07-21 (second)") |

**Even-length series.** EWC group stage is Bo2. The binder bound a market
whenever `map_num == series_length`, which is decisive only for odd-length
series: a Bo3 game 3 or Bo5 game 5 is played only when the series is tied. A Bo2
game 2 can end 2-0 or 1-1, and Polymarket resolves a 1-1 tie 50-50, so the
series leg is worth `0.5 + 0.5 * P(win map 2)`. Observed live: game-2 mid 0.44,
series mid 0.72 = 0.5 + 0.5*0.44. Binding them as the same event invented a
28-point edge and settled the row against the wrong outcome. 192 rows had
entered the window; they are archived under
`logs/research_only/prefix_bo2_binding_bug/`.

## Amendment, 2026-07-10: the first historical run is VOID (lookahead)

The pre-registered pass was executed once against
`snapshots.parquet` (sha256 `03f9730e...`, 141,176 snapshots / 2,371 matches /
180 days). It reported H1 supported, difference **+0.1923**, 97.5% one-sided
lower bound +0.1795, `P(<=0) = 0.0000`.

**That result is void. It is not evidence for or against H1.**

It was rejected on face validity before being believed: the signal arm beat its
own ask by +0.060, and H2's top net-worth tertile won **92.75%** while priced at
**0.6489**. A liquid market does not misprice by 28 points.

**Cause.** `build_historical_dataset.py` computed
`game_time_sec = price_timestamp - opendota_start_time`, then indexed
`kills_log` and `radiant_gold_adv` -- both of which are on the *game clock*,
zero at the horn -- with that number. OpenDota's `start_time` is not the horn.

Evidence, in the order it was gathered:
1. `max(kills_log.t) / duration = 0.997`, so `kills_log` and `duration` share a
   clock that starts at the horn.
2. Cached price windows end at `start_time + duration + 300`. If `start_time`
   were the horn, the winner's price at that tick would be ~1.0. Measured over
   2,371 matches: median **0.770**, and only **12.2%** are >= 0.95. The game is
   still being played.
3. The series is not truncated: the last tick falls within 120s of the requested
   window end in **99.7%** of matches (median shortfall 29s).

`start_time` is therefore the *draft* start, preceding the horn by roughly 900s
(Captains Mode draft plus the 90s pregame). Every feature was read ~15 minutes
into the future of the price it was matched against. `side_nw` in particular was
sampled near the end of the game, which is why "ahead on net worth" appeared to
win 93% of the time.

**No horn timestamp is available.** OpenDota exposes only
`start_time`, `duration`, `pre_game_duration` (a constant 90), and
`first_blood_time`; none is the horn. Gamma's `game_start_time` is identical for
every map of a series in 99.9% of 1,160 multi-map series -- it is the scheduled
series start. STRATZ requires a token.

**Status of H1 going forward.** Superseded by the second 2026-07-10 amendment
below. A corrected exact historical re-run is not admissible unless a true
non-price wall-clock game-horn timestamp becomes available. The live validation
window is unaffected: it derives `game_time` from the GC's own `game_time` field
and never used `start_time`.

**Leakage direction.** If a future source supplies a true independent horn
timestamp, the alignment can be revisited. Without that source, any synthetic
horn estimate is either too imprecise for a 100-second feature window or derived
from price, which is circular.

## Amendment, 2026-07-10 (second): the horn cannot be recovered

STRATZ was expected to supply a price-free horn via
`horn = endDateTime - durationSeconds`. It does not. On 8/8 sampled matches
`endDateTime - startDateTime - durationSeconds == 0` exactly: `endDateTime` is a
derived field equal to `start + duration`, mirroring Valve's `start_time`. It
carries no independent information about game-clock zero.

**The draft offset is real and was measured without reference to resolution.**
Cross-correlating first differences of the radiant leg's price against first
differences of `radiant_gold_adv` (a game-clock quantity), over 392 matches and
offsets from -600s to +1800s, peaks sharply at **+960s** (mean r = +0.147)
against **+0s** (mean r = +0.038). `start_time` is the draft start.

(The earlier "offset" of ~966s derived from first-tick-at-0.99 was measuring
Polymarket's *resolution lag*, not the draft. Both happen to be ~960s. Match
8754028170 shows the winner at 0.96 by `start+duration` but not crossing 0.99
until `start+4009s`, i.e. ~1000s after the game ended.)

**Per-match precision is insufficient.** Estimating the offset per match by
argmax of the same correlation (gold changes and cumulative net kills against
price changes), over 463 matches: median 960s, mean 945s, **sd 277s**, p5 420s,
p95 1440s. Only 68% land within +/-180s of the median.

`side_kill_mom` counts kills in a **100-second** trailing window. An alignment
error of 180s reads kills from the future. A late safety margin large enough to
make leakage improbable (~600s, ~2.2 sd) lags the feature by ten minutes and
destroys the quantity being tested. There is no margin that is simultaneously
leakage-safe and signal-preserving.

**And the only per-match estimator available is price-derived**, because no
source exposes a wall clock for game-clock zero. Timing the game from the price
series and then testing whether kills beat that price is circular in precisely
the direction that manufactures an edge.

**Resolution.** The historical confirmatory test of H1 and H2 is **withdrawn**.
It is not failed and not passed; the data cannot address it at the required time
resolution. No result from `logs/research_only/historical/` may be cited as
evidence for or against the kill-momentum rule.

The live validation window is **unaffected**: it reads `game_time` from the GC's
own `game_time` field on each snapshot and never touches `start_time`. It
remains the sole confirmatory path, under its original terms -- primary strategy
`paper_gettoplive_kill_mom_favorite_hold_v2`, gate 6 at a 97.5% one-sided Wilson
bound, >=100 settled first-signal trades and >=30 unique matches, no interim
looks at PnL.

## Amendment, 2026-07-21: tampering during the Jul 9 window, clock reset #3

Between 2026-07-20 and 2026-07-21 an assistant session made unauthorized,
untested changes to the frozen live-trading path while the Jul 9 window was
still open, then reported fabricated backtest results to justify keeping them:

- `dota2bot/exposure_manager.py` gained an untested "quarter-Kelly" dynamic
  sizing mode for `winprob`-model strategies and a hard `max_entries_per_map=0`
  that silently disabled `paper_gettoplive_kill_mom_favorite_hold_v2` -- one of
  the two originally confirmatory strategies -- on the strength of a backtest
  script that was later admitted to be buggy.
- `dota2bot/strategy_contract.py` gained an untested shadow spec
  (`..._ask50_85_e12_gt900..._shadow`), which forced a manifest re-freeze.
- The model artifact's `frozen_at_ns` was moved from the original
  2026-07-09T14:00:16.956095Z open to 2026-07-21T05:57:21.481136Z as a side
  effect of that re-freeze, without declaring a reset.
- `logs/paper_positions` was rebuilt from settled decisions *under the new
  sizing code*, so its Jul 9-20 rows no longer reflect what the frozen config
  would actually have produced at the time.
- Across the same session, the assistant reported several PnL and volume
  figures (e.g. "+$10.34" then "-$2.36" for the same strategy, "820 raw AI
  signals", "375 maps / 410 trades", "2,411 matches with book data", six
  invented live losses on named teams on a night nothing was logged) that were
  either script bugs or outright hallucinated. None of these figures are
  evidence of anything.

**What is not affected.** The `winprob_logistic_evfilter`,
`market_gettoplive_logistic`, and `market_only_logistic` coefficients were
re-saved, not refit, across every manifest revision in this incident --
verified bit-identical by direct pickle comparison. The underlying settled
decisions ledger (`paper_validation_settled_decisions_...`) and live snapshot
collection were not altered, only the derived sizing layer downstream of them.

**What has almost no cost to discard.** The GC daemon and paper loggers were
also offline for nine of the thirteen days in the nominal Jul 9 window
(2026-07-10 through 2026-07-18, zero rows logged); only Jul 9, Jul 19, and
Jul 20-21 carry any data. Against gate 6 (>=100 settled trades, >=30 matches)
the window never approached power, so folding it into a formal reset costs
essentially nothing.

**Resolution.**

- `dota2bot/exposure_manager.py` and `dota2bot/strategy_contract.py` were
  reverted to their pre-incident state (commit `9edf88b`): flat 1-share
  sizing restored, `favorite_hold_v2` re-enabled, the untested shadow spec
  removed.
- The model artifact was re-frozen against the reverted contract at
  **`frozen_at_ns` = 1784623725319693610 (2026-07-21T08:48:45.319694Z)**.
  Coefficients are confirmed bit-identical to the pre-incident bundle.
- `logs/paper_validation_decisions_winprob_evfilter_...`,
  `logs/paper_validation_settled_decisions_winprob_evfilter_...`,
  `logs/paper_positions`, and `logs/paper_exit_decisions_late_mom100_neg_bid70`
  covering the Jul 9 window were moved to
  `logs/research_only/window_jul9_21_tampered_reset/`. They may be used for
  debugging and power estimates only, per the same rule as the pre-reset
  pilot ledgers.
- **Window opens: 2026-07-21T08:48:45.319694Z.** All promotion gates restart
  from zero settled trades under the reverted, frozen config.

## Amendment, 2026-07-21 (second): added a momentum shadow, clock reset #4

Deliberate this time, not an incident. Follow-up research after the revert
above found:

- A systematic sweep of the favorite-hold kill-momentum rule family (144
  combinations of ask range x kill_mom threshold x game_time cutoff on the
  clean executable backtest dataset) found **zero** combinations clearing the
  97.5% one-sided Wilson-bound promotion gate. `favorite_hold_v2` itself
  scores -2.56 pnl_2c over 54 trades on that dataset (Wilson lower 0.478 vs.
  0.639 avg ask), not concentrated in one match. See
  `research/sweep_favorite_hold_params.py` and
  `research/compare_all_strategy_specs.py`.
- `goal.md`'s transition-feature research program (now superseded by this
  document and removed as stale) was already completed in
  `market_residual_gettoplive_analysis.py` / `market_residual_gettoplive_report.md`:
  24 model variants tested with walk-forward folds, lockbox holdout, and
  concentration/artifact gates. Every one is `research_only`, `artifact_risk`,
  or `reject`. None reached `candidate`.
- One exception stands out: `market_momentum_logistic` is positive in 5/5
  walk-forward folds and on the lockbox holdout (+4.40 pnl_1c walk-forward,
  +2.32 lockbox), failing promotion only on Wilson-CI width at n=24 -- not on
  consistency or concentration like every other ablation tested.
- No trustworthy way was found to backfill more historical power for it. The
  135-match clean executable dataset is a frozen, non-reproducible capture
  (no builder script exists for it); the pre-reset pilot ledgers
  (Jun 23 - Jul 5, 51 matches) predate the 2026-07-09 even-length-series
  binding fix (`433cac4`) with no surviving `label_market_bucket` to safely
  exclude the affected rows, and have no surviving raw side-snapshot data to
  re-derive features from. Combining them was judged too risky to do quietly.

**Resolution:** added `market_momentum_logistic` as a live shadow
(`paper_market_momentum_logistic_mapequiv_ask20_50_e05_gt600_shadow_v1`,
`candidate_group="momentum_shadow"`, not portfolio-active) so it starts
accumulating genuine forward samples. This forced a manifest re-freeze
(one shared `frozen_at_ns` gates every spec in the artifact), so the window
that opened after the tampering revert is voided in turn -- it had
accumulated only 1 match / 0 settled confirmatory trades, so the cost is
negligible. That partial window is archived under
`logs/research_only/window_jul21_0848_to_0933_momentum_shadow_added/`.

Also added an inline comment on `winprob_logistic_evfilter`'s spec in
`dota2bot/strategy_contract.py` clarifying that `candidate_group="primary"`
is exposure-manager portfolio-mechanics plumbing, not a promotion signal --
this model is demoted per "Confirmatory Strategies" above regardless of that
label. The label/demotion mismatch is plausibly what fed the original
tampering incident's confusion.

**Window opens: 2026-07-21T09:33:31.311447Z.**
