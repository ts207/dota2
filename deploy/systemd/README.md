# systemd user units

These are the units that actually run the bot. They live at
`~/.config/systemd/user/` and are copied here so the deployment is reviewable.

They were untracked once, and drifted: `dota2-paper.service` passed
`--eligibility-mode`, a flag `paper-log` has never accepted, and restarted 231
times without ever running. Every unit here sets `StartLimitBurst=5` so a unit
that cannot start lands in `failed` instead of hammering silently.

## Install

```sh
cp deploy/systemd/*.service deploy/systemd/*.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now dota2-gc dota2-live dota2-settle \
    dota2-paper dota2-settle-decisions dota2-positions dota2-exits
systemctl --user enable --now dota2-compact.timer dota2-gc-watchdog.timer
```

## Order

`dota2-gc` is the game-state feed and everything depends on it. `dota2-live`
declares `Requires=dota2-gc.service`: without the Game Coordinator the logger
polls order books with no idea what is happening in the games, which is exactly
the outage of 2026-07-05.

```
dota2-gc  ->  dota2-live  ->  dota2-settle
                          ->  dota2-paper  ->  dota2-settle-decisions
                                                 ->  dota2-positions
                                                       ->  dota2-exits
```

## Checking health

Liveness is not health. A loop can be up while collecting nothing:

```sh
python -m dota2bot runtime status --format text   # exits non-zero when blind
```

`runtime` is a read-only health check here; systemd owns the processes. It
refuses to start a loop that systemd is already running.

## Watchdog

The GC daemon can stay alive while silently disconnected from Steam: on
2026-07-21 it logged "disconnected from Steam" / "GC went not-ready" and never
recovered on its own, and `Restart=on-failure` is blind to this because the
process never exits. `dota2-gc-watchdog.timer` runs `scripts/gc_watchdog.py`
every 2 minutes; it restarts `dota2-gc.service` and `dota2-live.service`
whenever `dota2bot runtime status` reports unhealthy.

## Credentials

Every unit reads `EnvironmentFile=/home/tstuv/dota2/.env`, which is gitignored.
The Game Coordinator feed needs `STEAM_USERNAME` and `STEAM_REFRESH_TOKEN`.
`STEAM_API_KEY` is optional and unused unless `--allow-web-fallback` is passed.
