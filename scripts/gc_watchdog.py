"""Watchdog: restart the GC feed when the live pipeline goes blind.

Usage:
    python scripts/gc_watchdog.py [--logs-root logs] [--dry-run]

Why:
    `python -m dota2bot runtime status` already detects "polling markets but
    fetched_games == 0" -- the game-state source is down while the order-book
    poller keeps cycling. `Restart=on-failure` in the systemd units does not
    catch this, because the failure mode observed on 2026-07-21 was a process
    that stayed alive and logged "GC went not-ready" without exiting or ever
    reconnecting on its own. This script is meant to run on a timer and close
    that gap by restarting dota2-gc + dota2-live via systemctl when the
    pipeline reports unhealthy.

    dota2-live.service has `Requires=dota2-gc.service`, which stops dota2-live
    when dota2-gc stops, but does not restart it afterward. Both are
    restarted explicitly here so the feed actually resumes.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from dota2bot.runtime_supervisor import run_runtime_command

RESTART_UNITS = ("dota2-gc.service", "dota2-live.service")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--logs-root", default="logs")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    result = run_runtime_command(action="status", logs_root=Path(args.logs_root))
    if result.get("healthy", True):
        print("gc_watchdog: healthy")
        return

    reasons = result.get("data_health", {}).get("reasons", [])
    print(f"gc_watchdog: unhealthy: {reasons}")

    if args.dry_run:
        print("gc_watchdog: dry-run, not restarting")
        return

    for unit in RESTART_UNITS:
        print(f"gc_watchdog: restarting {unit}")
        subprocess.run(["systemctl", "--user", "restart", unit], check=True)

    print("gc_watchdog: restart issued")


if __name__ == "__main__":
    sys.exit(main())
