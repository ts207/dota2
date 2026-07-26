# Dota2 Research Bot

Logging-first Dota/Polymarket microstructure research workspace.

Current execution mode: **RESEARCH_ONLY**. The prior GetTopLive
kill-momentum family is registered as failed, there are zero confirmatory
strategies, new validation freezes are blocked, and runtime startup launches
data-collection processes only.

The core rule for this project: live/replay data must preserve the executable
side-snapshot contract represented by:

`certified_historical_taker_snapshots.parquet`

That means every side/snapshot row has mapped market identity, game state,
nearest executable book, and settlement fields when known.

## Maintained surfaces

- `dota2bot/`: collection, replay, causal book reconstruction, maker research,
  and fail-closed paper infrastructure.
- `research/`: reproducible historical data acquisition and the frozen
  kill-momentum assessment.
- `validation/`: content-addressed family verdicts, research contracts, and
  promotion results.
- `deploy/systemd/`: collection-only service templates.
- `tests/`: the maintained regression suite.

Generated predictions, trade ledgers, scratch experiments, credentials, and
runtime logs are intentionally excluded from Git. Historical conclusions that
still affect authorization are preserved as frozen JSON/Markdown under
`validation/`.

## Setup

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
cp .env.example .env
```

Run the maintained suite from the repository root:

```bash
.venv/bin/python -m pytest -q
```

Root test discovery is intentionally limited to `tests/`; historical probes
and scratch experiments are not maintained test modules.

Dependency profiles:

- `requirements-core.txt`: replay, paper validation, reports, and HTTP logger;
- `requirements-dev.txt`: maintained tests and critical-error lint;
- `requirements-live.txt`: ValvePython Game Coordinator daemon.

## Live authentication

The primary Game Coordinator feed does **not** use a Steam Web API key. It
requires `STEAM_USERNAME` and a Steam refresh token in `.env`; keep that file
untracked. Obtain the token through a trusted Steam/ValvePython
authentication flow. This repository intentionally does not include a login
script or accept plaintext credentials on a command line.

`STEAM_API_KEY` is optional and is used only when the legacy
`--allow-web-fallback` path is explicitly enabled. OpenDota settlement also
works without it.

Install the live stack separately:

```bash
.venv/bin/python -m pip install -r requirements-live.txt
```

## Extract Datasets

```bash
.venv/bin/python -m dota2bot extract
```

This extracts:

- `clean_executable_backtest_dataset_20260623.zip`
- `pattern_discovery_dataset_20260623.zip`
- `certified_research_dataset_v1.zip`
- `live_settled_top_of_book_20260721.zip`

into `datasets/`.

The first two archives are immutable source captures. New historical analyses
should use the certified archive:

```bash
# Expected to exit non-zero because the source captures contain known defects.
.venv/bin/python -m dota2bot dataset-audit --root .

# Deterministically rebuild both derived archives and their manifests.
.venv/bin/python -m dota2bot certify-datasets --root .

# Verify member hashes, grain, timestamps, and clock segmentation.
.venv/bin/python -m dota2bot verify-certified-data \
  --archive certified_research_dataset_v1.zip
```

Every rejected historical taker row is retained in
`historical_taker_rejects.parquet` with explicit reasons. The source audit
fails closed on duplicate grain, clock regression, ambiguous contract
mapping, future books, and conflicting settlement.

## Replay Smoke Run

```bash
.venv/bin/python -m dota2bot replay --limit 1000
```

Outputs:

- `logs/clean_side_snapshots/part-*.parquet`
- `logs/strategy_decisions/part-*.parquet`

The first log uses the exact executable-backtest schema.

## Maker-grade microstructure recorder

Record current Dota markets from Polymarket's public market WebSocket:

```bash
.venv/bin/python -m dota2bot microstructure-log \
  --discover-dota \
  --logs-root logs
```

The recorder writes:

- `clob_market_events`: full-book, price-change, last-trade, best-bid/ask,
  tick-size, and periodic REST reconciliation events;
- `clob_book_levels`: one row per full-depth price level or changed level;
- `clob_connection_events`: connect, heartbeat, reconnect-gap, subscription
  refresh, and reconciliation telemetry;
- `clob_reconstructed_books`: deterministic full-depth states with segment IDs,
  monotonic receive times, and explicit validity/rejection reasons;
- `clob_market_metadata`: V2 tick size, minimum order size, fee curve,
  taker-delay, RFQ, and order-age parameters.

The Dota token set is rediscovered every five minutes and updated on the same
WebSocket with subscribe/unsubscribe frames, preserving continuity for
unchanged assets. REST books are reconciled every minute. A hash mismatch,
connection gap, crossed book, malformed delta, or clock-ordering violation
invalidates that segment until a fresh WebSocket snapshot arrives.

Newly collected GC and market rows carry both wall time and Linux monotonic
time scoped by the boot ID. Subsecond research never falls back to wall time or
joins timestamps from different boots.

Audit continuity, timing, metadata coverage, GC cadence, and invalidation
reasons before using the data:

```bash
.venv/bin/python -m dota2bot microstructure-quality-report \
  --logs-root logs \
  --output validation/microstructure/quality-report.md
```

The readiness flag covers source integrity only; it does not replace the
minimum collection-duration, map-count, or profitability gates.

Measure the market reaction after the first local detection of a GC state
change:

```bash
.venv/bin/python -m dota2bot microstructure-reaction-report \
  --logs-root logs \
  --horizons-ms 100,250,500,1000,2000,5000,10000,30000 \
  --output validation/microstructure/reaction-report.md
```

This timestamp is local detection time, not the unknowable server-side event
time. Any invalid book segment is excluded from the reported reaction curve.

Simulate preregistered passive orders supplied as CSV or Parquet:

```bash
.venv/bin/python -m dota2bot maker-fill-report \
  --logs-root logs \
  --orders validation/microstructure/candidate-orders.parquet \
  --output validation/microstructure/maker-fill-report.md
```

The three scenarios are:

- pessimistic: no fill unless verified trade-through volume clears displayed queue
  depth and the complete order;
- base: partial fills from verified trade-through volume only;
- optimistic: base behavior plus cancellation credit capped at 50% of initial
  queue depth.

All scenarios enforce the recorded tick size and minimum order size, reject
post-only orders that would cross, stop at invalid segments, and apply the
market-specific fee contract. They are research simulations, not order
placement.

## Data Tiers

- Certified historical taker dataset: conservative top-of-book diagnostics
  only; not confirmatory evidence.
- Canonical pattern dataset: state/outcome hypothesis discovery only.
- Original clean and pattern archives: immutable lineage inputs, not direct
  analysis tables.
- Legacy live top-of-book archive: REST diagnostics only.
- Maker validation: requires newly collected full-depth books, trades,
  metadata, connection telemetry, and boot-scoped monotonic clocks.

No embedded dataset supports maker fills, subsecond latency claims, or strategy
promotion. New maker evidence must come from the full-depth collection path
and its strict `analyzable_map_count` qualification gate.
