# Historical Kill-Momentum Verdict

Date: 2026-07-10

## Verdict

The historical 100-second kill-momentum test is **VOID**.

It is not positive evidence. It is not negative evidence. It cannot be used to
promote, kill, or resize `paper_gettoplive_kill_mom_favorite_hold_v2`.

## Why The Test Is Void

The historical test compared:

- Polymarket price at wall-clock time `T`;
- Dota kill/net-worth features at derived `game_time = T - OpenDota start_time`.

That alignment is contaminated. OpenDota `start_time` appears to be
draft/lobby time, not clean game-clock zero. OpenDota `kills_log`,
`radiant_gold_adv`, and `duration` are on actual game clock. The script
therefore read later in-game information against earlier market prices.

That is lookahead.

## Fake Result

The withdrawn run reported:

- H1 difference: `+0.1923`;
- 97.5% one-sided lower bound: `+0.1795`;
- `P(<=0) = 0.0000`.

Those numbers are fake because the time axis was wrong. The decisive sanity
check was that the high net-worth tertile won roughly 93% at average ask around
0.65. A liquid market should not be wrong by that much. The run demonstrated
dataset contamination, not a usable edge.

## STRATZ Did Not Rescue The Test

The proposed STRATZ horn estimate was:

```text
horn = endDateTime - durationSeconds
```

But STRATZ returned `endDateTime = startDateTime + durationSeconds`, making end
time a derived field rather than an independent game-horn anchor. It does not
solve the historical alignment problem.

## Do Not Estimate Timing From Price

Do not infer per-match draft offset from Polymarket price movement and then test
whether game events beat price.

That is circular:

- price is used to align game time;
- the aligned game features are then tested against price.

This is circular in the direction that manufactures an edge.

## Effect On Live Paper

The live paper test is unaffected. It uses the live GC snapshot's own
`game_time` field on every row. It does not depend on OpenDota historical
`start_time`.

The real confirmatory evidence remains:

- controlled live-paper positions;
- near-live snapshots;
- real live `game_time`;
- real market asks;
- settled outcomes.

## Allowed Historical Work

Do not run another exact 100-second historical test unless a true non-price
wall-clock game-horn timestamp becomes available.

The only salvageable historical check is weaker and research-only:

- use a broad kill window, such as 10 minutes;
- add a large safety lag;
- test only whether broad kill dominance predicts wins beyond price;
- do not treat it as proof of the exact live rule.

If that coarse check passes, it only supports plausibility. If it fails across a
large sample, it is negative context for the rule, but it is still not the exact
100-second live test.

## Implemented Coarse Backtest

Use:

```bash
.venv/bin/python research/backtest_coarse_kill_dominance.py
```

Default configuration:

- fixed horn offset: 1800s after OpenDota `start_time`;
- kill window: trailing 600s;
- signal: side kills minus opponent kills in that window >= 1;
- ask band: [0.50, 0.80];
- output: `logs/research_only/historical/coarse_kill_dominance/`.

Latest default run:

- eligible snapshots: 18,588;
- matches: 1,467;
- days: 181;
- snapshot matched win-rate difference: +0.0501;
- 97.5% day-clustered lower bound: +0.0153;
- first-signal pseudo-trades: 1,630, win 66.2%, average price 0.6362,
  pseudo-edge +0.0258.
