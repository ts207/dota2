"""Walk OpenDota /proMatches back to 2025-09-01. Read-only, research use.

100 matches per page, paged by `less_than_match_id`. Cheap: ~40 calls.
Gives match_id, start_time, team names, league, radiant_win, series_id/type.

Writes logs/research_only/historical/pro_matches.parquet
"""

from __future__ import annotations

import datetime as dt
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

import pandas as pd

OUT = Path("logs/research_only/historical/pro_matches.parquet")
URL = "https://api.opendota.com/api/proMatches"
OLDEST = dt.datetime(2025, 9, 1, tzinfo=dt.UTC).timestamp()
FIELDS = [
    "match_id", "start_time", "duration", "radiant_win",
    "radiant_name", "dire_name", "radiant_team_id", "dire_team_id",
    "leagueid", "league_name", "series_id", "series_type",
]


def _get(url: str, retries: int = 5) -> list[dict]:
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "dota2bot-research"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.loads(resp.read())
        except (urllib.error.HTTPError, urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
            if attempt == retries - 1:
                print(f"    giving up: {exc}")
                return []
            time.sleep(3 * (attempt + 1))
    return []


def main() -> None:
    rows: list[dict] = []
    seen: set[int] = set()
    cursor: int | None = None
    while True:
        url = URL if cursor is None else f"{URL}?less_than_match_id={cursor}"
        batch = _get(url)
        if not batch:
            break
        new = 0
        for m in batch:
            mid = m.get("match_id")
            if mid is None or mid in seen:
                continue
            seen.add(mid)
            rows.append({k: m.get(k) for k in FIELDS})
            new += 1
        oldest = min(m["start_time"] for m in batch)
        cursor = min(m["match_id"] for m in batch)
        print(f"  {len(rows):6d} matches | oldest {dt.datetime.fromtimestamp(oldest, dt.UTC):%Y-%m-%d}", flush=True)
        if oldest < OLDEST or new == 0:
            break
        time.sleep(1.2)  # be polite to the free tier

    df = pd.DataFrame(rows)
    df = df[df.start_time >= OLDEST]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(OUT, index=False)
    print(f"\nwrote {len(df)} pro matches -> {OUT}")
    if not df.empty:
        lo, hi = df.start_time.min(), df.start_time.max()
        print(f"span: {dt.datetime.fromtimestamp(lo, dt.UTC):%Y-%m-%d} .. {dt.datetime.fromtimestamp(hi, dt.UTC):%Y-%m-%d}")
        print(f"parsed-detail fetches needed later: {len(df)}")


if __name__ == "__main__":
    main()
