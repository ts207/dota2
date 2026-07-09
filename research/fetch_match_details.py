"""Fetch OpenDota match details for joined matches. Resumable.

Only what the pre-registered test needs, so the cache stays small:
  * kills_log times per player -> kill counts over time (reconcile exactly vs GC)
  * radiant_gold_adv per minute -> side_nw for the H2 secondary hypothesis
  * radiant_win, duration

OpenDota free tier is rate limited (~60/min, and a daily cap). Set
OPENDOTA_API_KEY to lift it. Safe to kill and re-run: already-cached matches are
skipped.

Writes logs/research_only/historical/match_details/<match_id>.json
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

import pandas as pd

HIST = Path("logs/research_only/historical")
CACHE = HIST / "match_details"
SLEEP = float(os.environ.get("OPENDOTA_SLEEP", "1.1"))
KEY = os.environ.get("OPENDOTA_API_KEY", "").strip()


def _url(match_id: int) -> str:
    base = f"https://api.opendota.com/api/matches/{match_id}"
    return f"{base}?api_key={KEY}" if KEY else base


def _slim(d: dict) -> dict:
    """Keep only the fields the pre-registered analysis uses."""
    kills = []
    for p in d.get("players") or []:
        is_rad = p.get("isRadiant")
        for k in p.get("kills_log") or []:
            t = k.get("time")
            if t is not None and is_rad is not None:
                kills.append({"t": int(t), "radiant": bool(is_rad)})
    return {
        "match_id": d.get("match_id"),
        "start_time": d.get("start_time"),
        "duration": d.get("duration"),
        "radiant_win": d.get("radiant_win"),
        "radiant_score": d.get("radiant_score"),
        "dire_score": d.get("dire_score"),
        "radiant_gold_adv": d.get("radiant_gold_adv"),
        "kills_log": sorted(kills, key=lambda k: k["t"]),
        "parsed": d.get("radiant_gold_adv") is not None,
    }


def main() -> None:
    joined = pd.read_parquet(HIST / "joined_markets.parquet")
    CACHE.mkdir(parents=True, exist_ok=True)
    ids = sorted(joined.match_id.unique().tolist())
    todo = [m for m in ids if not (CACHE / f"{m}.json").exists()]
    print(f"{len(ids)} joined matches; {len(ids) - len(todo)} cached; {len(todo)} to fetch")
    if KEY:
        print("using OPENDOTA_API_KEY")

    fetched = failed = unparsed = 0
    for i, mid in enumerate(todo, 1):
        try:
            req = urllib.request.Request(_url(mid), headers={"User-Agent": "dota2bot-research"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                print(f"  rate limited at {i}; sleeping 60s")
                time.sleep(60)
                continue
            failed += 1
            time.sleep(SLEEP)
            continue
        except (urllib.error.URLError, OSError, json.JSONDecodeError):
            failed += 1
            time.sleep(SLEEP * 2)
            continue

        slim = _slim(raw)
        if not slim["parsed"]:
            unparsed += 1
        (CACHE / f"{mid}.json").write_text(json.dumps(slim), encoding="utf-8")
        fetched += 1
        if i % 100 == 0:
            print(f"  {i}/{len(todo)}  fetched={fetched} unparsed={unparsed} failed={failed}", flush=True)
        time.sleep(SLEEP)

    print(f"\ndone: fetched={fetched} unparsed={unparsed} failed={failed}")
    print(f"cache now holds {len(list(CACHE.glob('*.json')))} matches")


if __name__ == "__main__":
    main()
