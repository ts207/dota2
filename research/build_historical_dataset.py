"""VOIDED exact historical 100s kill-momentum snapshot builder.

This script is retained for audit only. Do not run it to create evidence for or
against the live 100-second kill-momentum rule. It derives game time from
`price_tick - OpenDota start_time`; OpenDota `start_time` is draft/lobby time,
while kills and gold are game-clock features, so the alignment reads future
game state against earlier prices.

See HISTORICAL_KILL_MOMENTUM_VERDICT.md.

Original intent:
Assemble minute-level snapshots for the pre-registered kill-momentum test.

For every joined match, emit one row per (side, price tick) with:

    game_time_sec   from the price tick's wall clock minus the match start
    book_best_ask   the traded price of that side's token  (no book exists)
    side_kill_mom   kills by this side in the trailing 100s, from kills_log
    side_nw         net-worth lead from this side's view, from radiant_gold_adv
    settled_win     did this side win the map

`side_kill_mom` mirrors `dota2bot.side_features`: a trailing 100s window with a
cap of 2x the window (LOOKBACK_SLACK_FACTOR), emitting NaN beyond it. Here the
price grid is a uniform 60s so the cap never binds, but the definition is kept
identical so the historical and live features mean the same thing.

`side_nw` is interpolated from OpenDota's per-minute `radiant_gold_adv`. It is
used only by H2 (secondary). H1 depends solely on kills, which reconcile
exactly against the GC feed; gold carries a median 887-gold offset and cannot
carry a thresholded rule.

Writes logs/research_only/historical/snapshots.parquet
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

HIST = Path("logs/research_only/historical")
OUT = HIST / "snapshots.parquet"
VOID_MESSAGE = (
    "VOIDED: exact historical 100s kill-momentum cannot be rebuilt from "
    "OpenDota start_time. See HISTORICAL_KILL_MOMENTUM_VERDICT.md."
)

KILL_WINDOW_SEC = 100
LOOKBACK_SLACK_FACTOR = 2.0  # matches dota2bot.side_features
MIN_GAME_TIME_SEC = 600      # pre-registered eligibility


def _kill_counts(kills: list[dict], times: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Cumulative radiant / dire kills at each game_time in `times`."""
    rad = np.array([k["t"] for k in kills if k["radiant"]], dtype=float)
    dire = np.array([k["t"] for k in kills if not k["radiant"]], dtype=float)
    return (
        np.searchsorted(np.sort(rad), times, side="right").astype(float),
        np.searchsorted(np.sort(dire), times, side="right").astype(float),
    )


def _trailing_delta(times: np.ndarray, values: np.ndarray, window: int) -> np.ndarray:
    """values(t) - values(t - window), NaN when the reference is too far back."""
    pos = np.searchsorted(times, times - window, side="right") - 1
    out = np.full(len(times), np.nan)
    valid = pos >= 0
    lookback = np.full(len(times), np.inf)
    lookback[valid] = times[valid] - times[pos[valid]]
    valid &= lookback <= window * LOOKBACK_SLACK_FACTOR
    out[valid] = values[valid] - values[pos[valid]]
    return out


def _rows_for_match(joined: pd.Series, detail: dict, price: dict) -> list[dict]:
    start = int(detail["start_time"])
    dur = int(detail["duration"] or 0)
    if dur <= 0 or not detail.get("kills_log"):
        return []
    radiant_win = bool(detail["radiant_win"])
    gold = detail.get("radiant_gold_adv") or []

    rad_leg = _radiant_leg(
        str(joined.outcome_a), str(joined.outcome_b), str(joined.radiant_name), str(joined.dire_name)
    )
    if rad_leg is None:
        return []  # ambiguous side mapping: drop rather than guess

    rows: list[dict] = []
    for leg, is_rad in (("a", rad_leg == "a"), ("b", rad_leg == "b")):
        hist = price.get(f"history_{leg}") or []
        if not hist:
            continue
        t = np.array([h["t"] - start for h in hist], dtype=float)
        p = np.array([h["p"] for h in hist], dtype=float)
        keep = (t >= MIN_GAME_TIME_SEC) & (t <= dur)
        if keep.sum() < 2:
            continue
        t, p = t[keep], p[keep]

        rad_k, dire_k = _kill_counts(detail["kills_log"], t)
        side_k = rad_k if is_rad else dire_k
        kill_mom = _trailing_delta(t, side_k, KILL_WINDOW_SEC)

        if gold:
            minute = np.clip(t / 60.0, 0, len(gold) - 1)
            g = np.interp(minute, np.arange(len(gold)), np.asarray(gold, dtype=float))
        else:
            g = np.full(len(t), np.nan)
        side_nw = g if is_rad else -g

        won = radiant_win if is_rad else (not radiant_win)
        for i in range(len(t)):
            rows.append(
                {
                    "match_id": int(joined.match_id),
                    "leg": leg,
                    "side_is_radiant": bool(is_rad),
                    "start_time": start,
                    "day": pd.Timestamp(start + int(t[i]), unit="s", tz="UTC").date().isoformat(),
                    "game_time_sec": float(t[i]),
                    "book_best_ask": float(p[i]),
                    "side_kill_mom": float(kill_mom[i]) if np.isfinite(kill_mom[i]) else np.nan,
                    "side_nw": float(side_nw[i]),
                    "settled_win": bool(won),
                    "leagueid": joined.leagueid,
                    "game_number": int(joined.game_number),
                }
            )
    return rows


def _norm(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum())


def _similarity(outcome: str, team: str) -> float:
    """Higher is a better match. Exact normalised equality dominates.

    Token overlap alone is not enough: "TEAM VISION" and "PARIVISION" share the
    token `vision` as a substring, and a two-character name like "OG" has no
    token longer than two characters at all.
    """
    if _norm(outcome) == _norm(team):
        return 2.0
    a = {w for w in outcome.lower().split() if len(w) >= 3}
    b = {w for w in team.lower().split() if len(w) >= 3}
    return 1.0 if (a & b) else 0.0


def _radiant_leg(outcome_a: str, outcome_b: str, radiant: str, dire: str) -> str | None:
    """Return 'a' or 'b' for whichever outcome is the radiant team, else None."""
    a_rad = _similarity(outcome_a, radiant) + _similarity(outcome_b, dire)
    b_rad = _similarity(outcome_b, radiant) + _similarity(outcome_a, dire)
    if a_rad > b_rad:
        return "a"
    if b_rad > a_rad:
        return "b"
    return None  # tie: refuse to guess the side mapping


def main() -> None:
    raise SystemExit(VOID_MESSAGE)
    joined = pd.read_parquet(HIST / "joined_markets.parquet")
    rows: list[dict] = []
    used = skipped = 0
    for _, j in joined.iterrows():
        mid = int(j.match_id)
        dp = HIST / "match_details" / f"{mid}.json"
        pp = HIST / "prices" / f"{mid}.json"
        if not (dp.exists() and pp.exists()):
            skipped += 1
            continue
        detail = json.loads(dp.read_text())
        price = json.loads(pp.read_text())
        got = _rows_for_match(j, detail, price)
        if got:
            rows.extend(got)
            used += 1
        else:
            skipped += 1

    df = pd.DataFrame(rows)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(OUT, index=False)
    print(f"matches used={used} skipped={skipped}")
    print(f"snapshots={len(df)}  matches={df.match_id.nunique() if len(df) else 0}  "
          f"days={df.day.nunique() if len(df) else 0}")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
