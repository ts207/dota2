"""Join Polymarket "Game N winner" markets to OpenDota pro matches.

Reuses the bot's own `_team_match` and `_detect_market_game_number` so the
historical join obeys the same rules as the live binder.

A market binds to a match when:
  * both team names match the market question (bot's `_team_match`), and
  * the market names game N, and the match is the Nth of its OpenDota series,
    ordered by start_time, and
  * the match starts within +/- 12h of the market's event window.

Writes logs/research_only/historical/joined_markets.parquet
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dota2bot.live_logger import _detect_market_game_number, _team_match  # noqa: E402

HIST = Path("logs/research_only/historical")
OUT = HIST / "joined_markets.parquet"
WINDOW_SEC = 12 * 3600

# PREREGISTRATION.md fixes the historical sample at 2025-09-24 .. 2026-06-17,
# disjoint from the pilot window (opens 2026-06-23) and the live validation
# window. The catalogue now extends past that; the committed bound wins.
SAMPLE_START = 1758672000  # 2025-09-24T00:00:00Z
SAMPLE_END = 1781740800  # 2026-06-18T00:00:00Z (exclusive)


def main() -> None:
    markets = pd.read_parquet(HIST / "gamma_markets.parquet")
    matches = pd.read_parquet(HIST / "pro_matches.parquet")
    print(f"markets={len(markets)}  pro_matches={len(matches)}")

    markets = markets[markets.question.notna()].copy()
    # `_detect_market_game_number` matches any "game N", which also catches prop
    # markets like "Total Kills Over/Under 56.5 in Game 2?" and "Game 3: Both
    # Teams Beat Roshan?". Require an explicit map-winner question first.
    is_map_winner = markets.question.str.contains(r"-\s*Game\s*\d+\s*Winner\s*$", case=False, regex=True, na=False)
    markets = markets[is_map_winner]
    markets["game_number"] = markets.question.map(_detect_market_game_number)
    mw = markets[markets.game_number.notna()].copy()
    mw["game_number"] = mw.game_number.astype(int)
    print(f'"Game N Winner" map markets: {len(mw)}')

    # market timestamp: prefer gameStartTime, else event start.
    # NB: pandas may parse to datetime64[us]; .astype("int64") then yields
    # microseconds, which silently dates every market to 1970. Go via
    # .timestamp() so the unit is unambiguous.
    ts = pd.to_datetime(mw.game_start_time.fillna(mw.event_start), utc=True, errors="coerce", format="mixed")
    mw["market_ts"] = ts.map(lambda x: x.timestamp() if pd.notna(x) else 0).astype("int64")
    mw = mw[mw.market_ts > SAMPLE_START]
    if not mw.empty:
        lo = pd.to_datetime(mw.market_ts.min(), unit="s", utc=True)
        hi = pd.to_datetime(mw.market_ts.max(), unit="s", utc=True)
        print(f"market timestamps span {lo:%Y-%m-%d} .. {hi:%Y-%m-%d}")

    matches = matches[matches.radiant_name.notna() & matches.dire_name.notna()].copy()
    before = len(matches)
    matches = matches[(matches.start_time >= SAMPLE_START) & (matches.start_time < SAMPLE_END)]
    print(f"pre-registered sample bound: {before} -> {len(matches)} matches "
          f"(2025-09-24 .. 2026-06-17, disjoint from pilot and live window)")
    # rank each series' games by start_time -> the game number within the series
    matches = matches.sort_values("start_time")
    has_series = matches.series_id.fillna(0) > 0
    matches["game_in_series"] = 1
    matches.loc[has_series, "game_in_series"] = (
        matches[has_series].groupby("series_id").cumcount() + 1
    )

    # bucket matches by day to keep the cross product small
    matches["day"] = matches.start_time // 86400

    rows = []
    by_day: dict[int, pd.DataFrame] = {d: g for d, g in matches.groupby("day")}
    for _, m in mw.iterrows():
        d0 = m.market_ts // 86400
        cand = pd.concat([by_day[d] for d in (d0 - 1, d0, d0 + 1) if d in by_day], ignore_index=True) \
            if any(d in by_day for d in (d0 - 1, d0, d0 + 1)) else None
        if cand is None or cand.empty:
            continue
        cand = cand[(cand.start_time - m.market_ts).abs() <= WINDOW_SEC]
        if cand.empty:
            continue
        q = str(m.question)
        ok = cand[
            cand.apply(lambda r: _team_match(str(r.radiant_name), q) and _team_match(str(r.dire_name), q), axis=1)
        ]
        ok = ok[ok.game_in_series == m.game_number]
        if len(ok) != 1:
            continue  # ambiguous or absent: drop rather than guess
        r = ok.iloc[0]
        try:
            tokens = json.loads(m.clob_token_ids)
            outcomes = json.loads(m.outcomes)
        except (TypeError, json.JSONDecodeError):
            continue
        if len(tokens) != 2 or len(outcomes) != 2:
            continue
        rows.append(
            {
                "match_id": int(r.match_id),
                "start_time": int(r.start_time),
                "duration": int(r.duration) if pd.notna(r.duration) else None,
                "radiant_name": r.radiant_name,
                "dire_name": r.dire_name,
                "radiant_win": bool(r.radiant_win),
                "leagueid": r.leagueid,
                "series_id": r.series_id,
                "game_number": int(m.game_number),
                "question": q,
                "market_id": m.market_id,
                "token_a": str(tokens[0]),
                "outcome_a": outcomes[0],
                "token_b": str(tokens[1]),
                "outcome_b": outcomes[1],
            }
        )

    df = pd.DataFrame(rows).drop_duplicates("match_id")
    df.to_parquet(OUT, index=False)
    print(f"\njoined {len(df)} match<->market pairs -> {OUT}")
    if not df.empty:
        print(f"unique matches: {df.match_id.nunique()}  leagues: {df.leagueid.nunique()}")
        d = pd.to_datetime(df.start_time, unit="s", utc=True)
        print(f"span: {d.min():%Y-%m-%d} .. {d.max():%Y-%m-%d}  ({d.dt.date.nunique()} distinct days)")
        print("\nOpenDota match-detail fetches required:", len(df))


if __name__ == "__main__":
    main()
