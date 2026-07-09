"""Measure how stale each live game-state feed is, in seconds.

Background
----------
`CMsgClientToGCFindTopSourceTVGames` returns the SourceTV *broadcast* feed. Every
row we have ever logged reports `delay = 900`, and anchoring our observed
`game_time` against OpenDota's replay-derived `start_time` puts our state a
median of 932s behind reality (IQR [870, 992]) on 50 of 50 matches.

The GC does hold undelayed state -- the game server pushes it via
`k_EMsgServerToGCRealtimeStats` -- but there is no `ClientToGC` message that
asks for it. Of the 283 ClientToGC messages, none mentions realtime stats. The
only client-facing exposure is Valve's HTTP wrapper, `GetRealtimeStats`, which
returns `CMsgDOTARealtimeGameStatsTerse`.

That message carries both `timestamp` and `game_time`, so a single call reveals
its own freshness. We compare it against the GC's `game_time` for the same
match at the same instant.

Usage
-----
    STEAM_API_KEY=... .venv/bin/python research/measure_feed_delay.py

Requires the gc-daemon to be running (systemctl --user status dota2-gc).
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

GC_IPC_URL = os.environ.get("GC_IPC_URL", "http://127.0.0.1:22222/")
REALTIME_URL = "https://api.steampowered.com/IDOTA2MatchStats_570/GetRealtimeStats/v1/"


def _load_env(path: Path = Path(".env")) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


def _get(url: str, timeout: float = 20.0) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "dota2bot-research"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def main() -> int:
    _load_env()
    key = os.environ.get("STEAM_API_KEY", "").strip()
    if not key:
        print("STEAM_API_KEY is empty. Get one at https://steamcommunity.com/dev/apikey")
        print("Without it GetRealtimeStats returns HTTP 403 and this test cannot run.")
        return 2

    try:
        gc = _get(GC_IPC_URL)
    except (urllib.error.URLError, OSError) as exc:
        print(f"gc-daemon unreachable at {GC_IPC_URL}: {exc}")
        print("start it with: systemctl --user start dota2-gc")
        return 2

    games = gc.get("games") or {}
    if not games:
        print("gc-daemon reports no live games right now; try again during a tournament.")
        return 1

    print(f"{'match':12s} {'gc_gt':>8s} {'rt_gt':>8s} {'rt-gc':>8s} {'rt_ts-wall':>11s}  verdict")
    lags = []
    for match_id, game in games.items():
        server_id = game.get("server_steam_id")
        gc_gt = game.get("game_time")
        if not server_id:
            continue
        wall = time.time()
        try:
            rt = _get(f"{REALTIME_URL}?key={key}&server_steam_id={server_id}")
        except urllib.error.HTTPError as exc:
            print(f"{match_id:12s} HTTP {exc.code} from GetRealtimeStats")
            continue
        except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
            print(f"{match_id:12s} unreachable: {exc}")
            continue

        match = rt.get("match") or {}
        rt_gt = match.get("game_time")
        rt_ts = match.get("timestamp")
        if rt_gt is None:
            print(f"{match_id:12s} no game_time in response (keys: {sorted(rt)[:5]})")
            continue

        gap = rt_gt - (gc_gt or 0)
        ts_gap = (rt_ts - wall) if rt_ts else float("nan")
        lags.append(gap)
        verdict = "realtime is FRESHER" if gap > 300 else ("same feed" if abs(gap) < 120 else "unclear")
        print(f"{match_id:12s} {gc_gt:8.0f} {rt_gt:8.0f} {gap:+8.0f} {ts_gap:+11.1f}  {verdict}")
        time.sleep(1.0)

    if not lags:
        print("\nno comparable games; nothing concluded.")
        return 1

    median = sorted(lags)[len(lags) // 2]
    print(f"\nmedian (realtime game_time - GC game_time) = {median:+.0f}s over {len(lags)} games")
    if median > 300:
        print("=> GetRealtimeStats is materially fresher than the SourceTV feed.")
        print("   Switching the game-state source removes the ~900s handicap.")
    elif abs(median) < 120:
        print("=> Both feeds carry the same delay. GetRealtimeStats buys nothing;")
        print("   the ~900s staleness is imposed upstream and is not avoidable this way.")
    else:
        print("=> Inconclusive. Re-run across more games.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
