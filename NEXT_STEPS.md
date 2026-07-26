# Next steps

Current state: `RESEARCH_ONLY`. The failed kill-momentum family remains
disabled, there are zero confirmatory strategies, and no order-placement path
is enabled.

## Completed in the current tranche

1. Full-depth books are reconstructed from WebSocket snapshots and absolute
   level changes.
2. Every valid book belongs to a continuous segment. Disconnects, token
   removal, REST hash mismatches, malformed updates, crossed books, quote
   inconsistencies, and receive-time inversions invalidate the segment.
3. Market subscriptions refresh in place; unchanged token streams no longer
   reconnect every five minutes.
4. GC and market observations use a common monotonic clock plus Linux boot ID.
5. Reaction analysis covers 100 ms, 250 ms, 500 ms, 1 s, 2 s, 5 s, 10 s, and
   30 s without looking ahead.
6. Passive orders can be replayed with pessimistic, base, and bounded
   optimistic queue/fill assumptions.
7. Maker simulations enforce dynamic market constraints and emit post-fill
   markouts.
8. Qualification now counts only strictly analyzable maps: one settled,
   exactly mapped market pair with both tokens, as-of metadata, bounded GC
   gaps, and paired valid-book coverage.
9. Missing PONGs invalidate the queue segment. Book, trade, and metadata
   records are ordered and joined using the common monotonic clock and boot ID.
10. GC changes are bundled into one canonical map event before token-relative
    reaction measurement.
11. `stable_state_discount_maker_v1` is frozen as a one-sided research policy.
    It requires a content-addressed fair-value model, a lower confidence bound,
    five seconds without a material event, and immediate event-driven cancel.
12. A dedicated maker promotion harness evaluates pessimistic and base fills,
    executable liquidation markouts, clustered uncertainty, league
    concentration, and performance without the best league. Optimistic fills
    cannot promote.
13. Equivalent contracts are routed only with matching settlement-rule hashes.
    Complement locks remain observer-only and include an atomicity buffer.
14. Historical data now has a deterministic fail-closed audit and certified
    rebuild. The build coalesces complementary state rows, segments every game
    clock regression, emits row-level rejection reasons, and content-hashes
    every output.
15. The legacy mixed `testable_data.zip` was replaced by a manifested live
    REST/top-of-book archive with no duplicated historical member.

## Current authorization

- System mode: `RESEARCH_ONLY`
- Confirmatory strategies: zero
- Live order paths: disabled
- Maker candidate: frozen research definition, not validated
- Maker promotion evidence: none
- Maker rebates: excluded from all promotion P&L
- Certified historical taker data: 1,904 rows / 70 matches, research-only
- Canonical pattern data: 38,231 rows / 292 matches, hypothesis-only
- Maker-grade retained maps: zero

## Execution plan

### Phase 1 — collection qualification

Run `dota2-live`, `dota2-microstructure`, and settlement only. Collect at least
24 continuous hours before the first quality readout, then continue until at
least 100 completed maps are available.

Reject data windows when any of these occur:

- missing or changed boot ID;
- connection or subscription gap;
- REST/WebSocket hash mismatch before resnapshot;
- invalid, crossed, locked, one-sided, or stale reconstructed state;
- unresolved token-to-map binding;
- missing market execution metadata.

Report:

- valid reconstructed-state percentage;
- invalid minutes and reasons per token;
- reconnect and resnapshot recovery time;
- GC observation cadence;
- book/trade event cadence;
- complete-map count and league concentration.

### Phase 2 — causal reaction study

Run `microstructure-reaction-report` on a frozen source manifest. For kills,
net-worth jumps, and later preregistered structure events, estimate:

- best bid, best ask, midpoint, spread, and top-level depth at each horizon;
- time to first repricing;
- directional trade volume;
- remaining directional markout after feasible 100 ms, 250 ms, 500 ms, 1 s,
  and 2 s arrival assumptions.

If the price reaction is complete before feasible arrival, close the
state-update-lag taker hypothesis. Do not compensate by tuning event thresholds.

Before interpreting effects, add matched no-event controls and cluster the
analysis by series or tournament-day. Treat the current pretrend field as a
diagnostic, not a complete causal control.

### Phase 3 — maker candidate generation

Freeze a development-tier probability model that emits `fair_prob`,
`fair_prob_se`, and `fair_model_hash`. Then generate orders only from
development-tier maps:

- one-sided post-only value bids;
- cancel on any material GC update;
- no continuous two-sided quoting;
- no order below the recorded minimum size;
- no price outside the recorded tick grid.

The candidate generator and routing policy are already frozen. Do not change
their thresholds after viewing validation results.

### Phase 4 — fill and adverse-selection gate

For each candidate require:

- positive expected value under pessimistic and base fills;
- positive 1 s, 5 s, and 30 s post-fill markouts after inventory direction;
- positive results after removing the best league;
- no league above 25% of profit;
- cluster-bootstrap 95% lower bound above zero;
- at least 100 independent map exposures, with 200 preferred.

The optimistic scenario is diagnostic only and cannot promote a strategy.

### Phase 5 — forward validation

Only a candidate passing every historical gate may create a new frozen forward
epoch. Keep the lockbox closed until then. After forward validation passes,
allow a separate $2–$5 passive-order calibration plan with hard kill switches;
do not enable general live trading.

## Immediate execution order

1. Treat `certified_research_dataset_v1.zip` as the only historical analysis
   input; do not read the original source tables directly.
2. Deploy the collection-only stack on the persistent Linux host.
3. Collect at least 24 single-boot hours and 100 strictly analyzable maps.
4. Run `microstructure-quality-report`; stop if `analysis_ready` is false.
5. Freeze a development-only calibrated fair-value model with uncertainty.
6. Generate `stable-state-maker-candidates`.
7. Run `maker-fill-report` and persist all three scenarios.
8. Run `maker-promotion-report`; only pessimistic and base can pass.
9. If historical gates pass, freeze a separate forward epoch. Keep live orders
   disabled until that epoch also passes.
