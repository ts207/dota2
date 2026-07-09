"""Cache every closed Polymarket dota-2 market. Read-only, research use.

Gamma's `offset` hard-fails past ~2000 and its default ordering is not
chronological, so a naive offset walk silently truncates history -- an earlier
version of this script lost every event after 2026-06-17 without erroring. We
page by `start_date_min`/`start_date_max` day windows instead, which keeps each
window far below the offset ceiling.

Writes logs/research_only/historical/gamma_markets.parquet
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

import pandas as pd

OUT = Path("logs/research_only/historical/gamma_markets.parquet")
URL = "https://gamma-api.polymarket.com/events"
START = dt.date(2025, 9, 1)
END = dt.date.today() + dt.timedelta(days=1)
WINDOW_DAYS = 3


def _get(url: str, retries: int = 5) -> list[dict]:
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"Accept-Encoding": "gzip, deflate", "User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=45) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return json.loads(raw)
        except urllib.error.HTTPError as exc:
            if exc.code == 422:  # offset past the ceiling: end of this window
                return []
            if attempt == retries - 1:
                raise
        except (urllib.error.URLError, OSError, json.JSONDecodeError):
            if attempt == retries - 1:
                raise
        time.sleep(2 * (attempt + 1))
    return []


def _market_rows(ev: dict) -> list[dict]:
    return [
        {
            "event_id": str(ev.get("id") or ""),
            "event_title": ev.get("title"),
            "event_start": ev.get("startDate"),
            "event_end": ev.get("endDate"),
            "market_id": str(m.get("id") or ""),
            "question": m.get("question"),
            "slug": m.get("slug"),
            "game_start_time": m.get("gameStartTime"),
            "market_start": m.get("startDate"),
            "market_end": m.get("endDate"),
            "clob_token_ids": m.get("clobTokenIds"),
            "outcomes": m.get("outcomes"),
            "outcome_prices": m.get("outcomePrices"),
            "closed": m.get("closed"),
        }
        for m in ev.get("markets", [])
    ]


def main() -> None:
    seen: set[str] = set()
    rows: list[dict] = []
    day = START
    while day < END:
        hi = day + dt.timedelta(days=WINDOW_DAYS)
        offset = 0
        while True:
            url = (
                f"{URL}?series_slug=dota-2&closed=true&limit=100&offset={offset}"
                f"&start_date_min={day.isoformat()}T00:00:00Z"
                f"&start_date_max={hi.isoformat()}T00:00:00Z"
            )
            batch = _get(url)
            if not batch:
                break
            for ev in batch:
                eid = str(ev.get("id") or "")
                if eid and eid not in seen:
                    seen.add(eid)
                    rows.extend(_market_rows(ev))
            offset += 100
            if len(batch) < 100:
                break
        print(f"  {day} .. {hi}: {len(seen)} events, {len(rows)} markets", flush=True)
        day = hi

    df = pd.DataFrame(rows)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(OUT, index=False)
    print(f"\nwrote {len(df)} markets from {len(seen)} events -> {OUT}")
    if not df.empty:
        s = df.event_start.dropna()
        print(f"span: {s.min()} .. {s.max()}")


if __name__ == "__main__":
    main()
