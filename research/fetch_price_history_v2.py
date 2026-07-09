"""Fetch CLOB 60-second price history for each joined market token. Resumable.

`prices-history` returns a single price per timestamp -- no bid, no ask, no
size. That is why the pre-registered test (H1) compares two arms *within matched
ask deciles*: both arms then carry the same unobserved spread and it cancels.
No PnL is claimed from this data.

Fetches only the game window [start_time - 300, start_time + duration + 300].

Writes logs/research_only/historical/prices/<match_id>.json
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path

import pandas as pd

HIST = Path("logs/research_only/historical")
CACHE = HIST / "prices_v2"
URL = "https://clob.polymarket.com/prices-history"
SLEEP = 0.35


def _get(url: str, retries: int = 4) -> dict | None:
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "dota2bot-research"})
            with urllib.request.urlopen(req, timeout=45) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 404):
                return None
            if attempt == retries - 1:
                return None
        except (urllib.error.URLError, OSError, json.JSONDecodeError):
            if attempt == retries - 1:
                return None
        time.sleep(2 * (attempt + 1))
    return None


def main() -> None:
    joined = pd.read_parquet(HIST / "joined_markets.parquet")
    CACHE.mkdir(parents=True, exist_ok=True)
    todo = [r for _, r in joined.iterrows() if not (CACHE / f"{int(r.match_id)}.json").exists()]
    print(f"{len(joined)} markets; {len(joined) - len(todo)} cached; {len(todo)} to fetch")

    got = empty = 0
    for i, r in enumerate(todo, 1):
        dur = int(r.duration) if pd.notna(r.duration) else 3600
        lo = int(r.start_time) - 300
        hi = int(r.start_time) + 2400 + dur + 600
        out: dict = {"match_id": int(r.match_id), "start_time": int(r.start_time), "duration": dur}
        n = 0
        for leg, tok in (("a", r.token_a), ("b", r.token_b)):
            d = _get(f"{URL}?market={tok}&startTs={lo}&endTs={hi}&fidelity=1")
            hist = (d or {}).get("history") or []
            out[f"token_{leg}"] = str(tok)
            out[f"outcome_{leg}"] = r[f"outcome_{leg}"]
            out[f"history_{leg}"] = hist
            n += len(hist)
            time.sleep(SLEEP)
        if n == 0:
            empty += 1
        (CACHE / f"{int(r.match_id)}.json").write_text(json.dumps(out), encoding="utf-8")
        got += 1
        if i % 100 == 0:
            print(f"  {i}/{len(todo)}  written={got} empty={empty}", flush=True)

    print(f"\ndone: written={got} empty={empty}")
    print(f"cache now holds {len(list(CACHE.glob('*.json')))} matches")


if __name__ == "__main__":
    main()
