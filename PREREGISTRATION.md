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

## Historical Validation Of The Kill-Momentum Rule

The live window needs ~14-16 more collection days. A disjoint historical sample
can answer the same question sooner. This section is committed **before any
historical data is fetched or inspected.**

**Sample.** Polymarket "Game N winner" markets joined to OpenDota pro matches,
`2025-09-24` to `2026-06-17`. This interval is **disjoint from the pilot
window** (2026-06-23 to 2026-07-05) and from the live validation window. Roughly
3,400 matches over ~266 days.

**Why this rule and not the model.** `side_kill_mom` needs only kills, game time
and price. Net worth is far noisier across feeds: OpenDota's `radiant_gold_adv`
correlates 0.983 with the GC's `radiant_lead` but carries a median absolute
difference of **887 gold**. A rule thresholded on kills tolerates that; one
thresholded on net worth does not. The winprob model depends on net worth and is
not testable this way.

**Correction, recorded before any outcome was computed.** An earlier draft of
this section claimed kill counts reconcile *exactly*. That was inferred from a
single match. Measured across 300 cached matches, OpenDota's `kills_log`
reconstructs the final team score exactly on 152 of them, with a **median
difference of 0** and a mean of **-0.25** (radiant) / **-0.22** (dire), range
-3..+5. A handful of hero deaths carry no player killer and never enter
`kills_log`.

This matters because `side_kill_mom >= 1` is a threshold. A kill missing from a
trailing 100s window demotes a true signal snapshot into the control arm. That
is misclassification **toward the null**: it can only attenuate the measured
H1 difference, never manufacture one. The test therefore remains valid and is,
if anything, conservative. No change is made to H1, H2, the estimator, the
sample, or the stopping rule.

**Primary hypothesis (H1), one-sided.** Among snapshots with `book_best_ask` in
`[0.50, 0.80]`, `game_time_sec > 600`, and a fresh source,
`P(win | side_kill_mom >= 1) > P(win | side_kill_mom < 1)`.

**Estimator.** Win-rate difference between arms, matched within ask deciles.
Confidence interval by bootstrap clustered on **calendar day**. The matched
contrast is chosen because `prices-history` returns a single price, with no bid,
ask or size: both arms are then priced identically and the contrast is
independent of the unobserved spread. No PnL is claimed from historical data.

**Secondary hypothesis (H2), one-sided, directional.** Among `side_kill_mom >= 1`
signals, the edge is **decreasing in `side_nw`** (net-worth lead). Tested as the
sign of the slope of win-rate on `side_nw` tertile, day-clustered.

H2 is stated because the pilot showed edge +0.219 / +0.108 / -0.042 across
behind / even / ahead tertiles. That is **eleven trades in the top bucket**,
found by slicing 31 trades three ways. It is recorded here as a hypothesis
precisely so it cannot later be presented as a finding. H2 does not gate
promotion and cannot promote a strategy on its own.

**Stopping and multiplicity.** Two hypotheses, both one-sided, both fixed above.
Wilson / bootstrap bounds at 97.5%. The dataset is built and frozen before any
outcome is computed. Exactly one analysis pass is run. Any subsequent slice is
exploratory and must be labelled as such.

**What a pass means.** H1 passing on the historical sample is *supporting*
evidence, not promotion. Promotion still requires the live forward window to
meet its own gates. Historical data cannot demonstrate executability: it has no
book, no spread, no size, and no `executable_snapshot`.

**What a failure means.** If H1 fails on ~266 days, the kill-momentum rule is
dead and the live window should be closed early rather than run for another
three weeks.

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

**Status of H1 going forward.** The hypothesis, sample, estimator, arms and
stopping rule are unchanged; only the time axis was wrong. But the analyst has
now seen a (contaminated) outcome. Any corrected re-run is therefore recorded as
**confirmatory with disclosure**, not blind confirmatory, and this amendment is
committed before the corrected run is written. The live validation window is
unaffected: it derives `game_time` from the GC's own `game_time` field and never
used `start_time`.

**Leakage direction, for whichever fix is chosen.** If the horn estimate is
*later* than the true horn, computed game time is *earlier* than true, so every
feature is read from the strict past. That is safe and merely attenuating. If it
is earlier, features read the future. Any fix must therefore bias the horn late.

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
