# systemd user units

These reviewable unit templates are rendered into `~/.config/systemd/user/`.
The installer validates the checkout, Python executable, and credentials file
before replacing the portable placeholders.

They were untracked once, and drifted: `dota2-paper.service` passed
`--eligibility-mode`, a flag `paper-log` has never accepted, and restarted 231
times without ever running. Every unit here sets `StartLimitBurst=5` so a unit
that cannot start lands in `failed` instead of hammering silently.

## Install

```sh
python scripts/install_systemd_units.py \
    --project-root "$PWD" \
    --python "$PWD/.venv/bin/python" \
    --env-file "$PWD/.env"
systemctl --user daemon-reload
systemctl --user enable --now dota2-gc dota2-live dota2-microstructure dota2-settle
systemctl --user enable --now dota2-compact.timer dota2-gc-watchdog.timer
```

## Order

`dota2-gc` is the game-state feed and `dota2-live`
declares `Requires=dota2-gc.service`: without the Game Coordinator the logger
polls order books with no idea what is happening in the games, which is exactly
the outage of 2026-07-05.

```
dota2-gc  ->  dota2-live  ->  dota2-settle
network   ->  dota2-microstructure
```

The repository is currently `RESEARCH_ONLY`. Do not enable `dota2-paper`,
`dota2-settle-decisions`, `dota2-positions`, or `dota2-exits` until a new
family clears the preregistered historical gates and the frozen contract is
explicitly switched to forward validation.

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

Every rendered unit reads the selected environment file, which should remain
outside version control.
The Game Coordinator feed needs `STEAM_USERNAME` and `STEAM_REFRESH_TOKEN`.
`STEAM_API_KEY` is optional and unused unless `--allow-web-fallback` is passed.
