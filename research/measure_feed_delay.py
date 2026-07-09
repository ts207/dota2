"""Measure how stale each live game-state feed is, in seconds.

Background
----------
The GC feed is NOT broadcast-delayed. That was investigated carefully and the
delay hypothesis was rejected:

* `CSourceTVGameSmall.delay` is 900 on every row we have ever logged. It is the
  SourceTV *video* delay for spectator clients, not the staleness of this
  metadata.
* `game_time` advances at slope 1.0004 against our wall clock.
* Cross-correlating market price changes against our game-state changes over
  50 matches peaks at lag **-60s** (r=0.102), tied with lag 0 (r=0.095). The
  -900s bucket sits at 0.052, indistinguishable from noise. If we were 15
  minutes behind, the price would lead our state by 15 minutes. It does not.
* The gap between our implied horn and OpenDota's `start_time` is *variable*
  (mean 890s, sd 178s, range 614-1797s). A fixed delay would be a spike at 900.
  That gap is pre-game: draft, loading, horn countdown. OpenDota's `start_time`
  is match creation, not the horn -- anchoring on it produced a 900s artifact.

What IS real: the GC refreshes each game's state every ~47s (median, p90 67s).
So our state is stale by up to one refresh interval, which is the -60s peak.

Whether that can be improved is the open question. `GetRealtimeStats` is Valve's
HTTP wrapper over `CMsgDOTARealtimeGameStatsTerse`, fed by the game server via
`k_EMsgServerToGCRealtimeStats`. There is no `ClientToGC` message that asks the
GC for it -- of 283, none mentions realtime stats -- so the Web API is the only
client-facing route.

`MatchDetails` carries both `timestamp` and `game_time`, so a single call
reveals its own freshness. This script compares it against the GC's `game_time`
for the same match at the same instant. A gap of tens of seconds means the
endpoint refreshes faster than the GC's ~47s and is worth polling; a gap near
zero means both share a cadence and there is nothing to gain.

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
        # The GC refreshes every ~47s, so a gap in that band means realtime is
        # simply more current; a large gap would mean a genuine delay we missed.
        if gap > 120:
            verdict = "realtime much fresher"
        elif gap > 20:
            verdict = "realtime fresher (sub-refresh)"
        else:
            verdict = "same cadence"
        print(f"{match_id:12s} {gc_gt:8.0f} {rt_gt:8.0f} {gap:+8.0f} {ts_gap:+11.1f}  {verdict}")
        time.sleep(1.0)

    if not lags:
        print("\nno comparable games; nothing concluded.")
        return 1

    median = sorted(lags)[len(lags) // 2]
    print(f"\nmedian (realtime game_time - GC game_time) = {median:+.0f}s over {len(lags)} games")
    print("reference: the GC refreshes each game every ~47s (median), p90 67s.")
    if median > 120:
        print("=> GetRealtimeStats is materially fresher. Worth switching the feed.")
    elif median > 20:
        print("=> GetRealtimeStats leads the GC by less than one GC refresh interval.")
        print("   Polling it would cut our state staleness from ~47s toward a few seconds.")
    else:
        print("=> Same cadence. GetRealtimeStats buys nothing; the GC feed is already current.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
