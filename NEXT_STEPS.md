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

### Phase 3 — maker candidate generation

Generate orders only from development-tier maps:

- one-sided post-only value bids;
- cancel on any material GC update;
- no continuous two-sided quoting;
- no order below the recorded minimum size;
- no price outside the recorded tick grid.

Freeze the candidate-order generator before running fill simulation.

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
