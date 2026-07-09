"""Cache every closed Polymarket dota-2 market. Read-only, research use.

Writes logs/research_only/historical/gamma_markets.parquet
"""
from __future__ import annotations
import gzip, json, time, urllib.request
from pathlib import Path
import pandas as pd

OUT = Path("logs/research_only/historical/gamma_markets.parquet")
URL = "https://gamma-api.polymarket.com/events"


def _get(url: str, retries: int = 4) -> list[dict]:
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"Accept-Encoding": "gzip, deflate", "User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=45) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return json.loads(raw)
        except Exception as exc:
            if attempt == retries - 1:
                raise
            time.sleep(2 * (attempt + 1))
    return []


def main() -> None:
    rows, offset = [], 0
    while True:
        try:
            batch = _get(f"{URL}?series_slug=dota-2&closed=true&limit=100&offset={offset}")
        except Exception as exc:
            print(f"stop at offset {offset}: {exc}")
            break
        if not batch:
            break
        for ev in batch:
            for m in ev.get("markets", []):
                rows.append(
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
                        "umaResolutionStatus": m.get("umaResolutionStatus"),
                        "closed": m.get("closed"),
                    }
                )
        offset += 100
        if offset % 500 == 0:
            print(f"  offset {offset}: {len(rows)} markets", flush=True)
    df = pd.DataFrame(rows)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(OUT, index=False)
    print(f"wrote {len(df)} markets -> {OUT}")


if __name__ == "__main__":
    main()
