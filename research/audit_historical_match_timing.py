"""Audit historical match timing fields and price-window alignment.

This script is diagnostic only. It explains what the cached historical data can
and cannot support:

* OpenDota `start_time + duration` is not a reliable market-resolution moment.
* Price histories usually continue after `start_time + duration`.
* Winner prices near `start_time + duration` are often far below 1.0, which is
  consistent with `start_time` preceding true game-clock zero.
* Fixed late offsets trade sample size for leakage safety; per-match offsets
  inferred from price must not be used for an edge test.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

HIST = Path("logs/research_only/historical")
DEFAULT_OUT = HIST / "timing_audit"


def _norm(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum())


def _similarity(outcome: str, team: str) -> float:
    if _norm(outcome) == _norm(team):
        return 2.0
    a = {w for w in outcome.lower().split() if len(w) >= 3}
    b = {w for w in team.lower().split() if len(w) >= 3}
    return 1.0 if (a & b) else 0.0


def _radiant_leg(row: pd.Series) -> str | None:
    a_rad = _similarity(str(row.outcome_a), str(row.radiant_name)) + _similarity(str(row.outcome_b), str(row.dire_name))
    b_rad = _similarity(str(row.outcome_b), str(row.radiant_name)) + _similarity(str(row.outcome_a), str(row.dire_name))
    if a_rad > b_rad:
        return "a"
    if b_rad > a_rad:
        return "b"
    return None


def _price_path(hist_dir: Path, match_id: int) -> Path | None:
    for subdir in ("prices_v2", "prices"):
        path = hist_dir / subdir / f"{match_id}.json"
        if path.exists():
            return path
    return None


def _last_price_at(history: list[dict], target: int) -> float:
    rows = [h for h in history if int(h.get("t", 0)) <= target]
    if not rows:
        return float("nan")
    return float(max(rows, key=lambda h: int(h["t"]))["p"])


def _first_crossing_lag(history: list[dict], target: int, threshold: float) -> float:
    rows = sorted(history, key=lambda h: int(h.get("t", 0)))
    for h in rows:
        if int(h.get("t", 0)) >= target and float(h.get("p", 0.0)) >= threshold:
            return float(int(h["t"]) - target)
    return float("nan")


def _match_row(joined: pd.Series, price: dict) -> dict | None:
    rad_leg = _radiant_leg(joined)
    if rad_leg is None:
        return None
    winner_leg = rad_leg if bool(joined.radiant_win) else ("b" if rad_leg == "a" else "a")
    loser_leg = "b" if winner_leg == "a" else "a"
    winner_hist = price.get(f"history_{winner_leg}") or []
    loser_hist = price.get(f"history_{loser_leg}") or []
    all_ticks = sorted(
        [int(h["t"]) for h in winner_hist if "t" in h]
        + [int(h["t"]) for h in loser_hist if "t" in h]
    )
    if not all_ticks:
        return None

    start = int(joined.start_time)
    duration = int(joined.duration or price.get("duration") or 0)
    nominal_end = start + duration
    return {
        "match_id": int(joined.match_id),
        "start_time": start,
        "duration": duration,
        "nominal_end": nominal_end,
        "leagueid": int(joined.leagueid) if pd.notna(joined.leagueid) else None,
        "game_number": int(joined.game_number) if pd.notna(joined.game_number) else None,
        "first_tick_minus_start": min(all_ticks) - start,
        "last_tick_minus_start": max(all_ticks) - start,
        "last_tick_minus_nominal_end": max(all_ticks) - nominal_end,
        "winner_price_at_nominal_end": _last_price_at(winner_hist, nominal_end),
        "loser_price_at_nominal_end": _last_price_at(loser_hist, nominal_end),
        "winner_cross_95_lag_from_nominal_end": _first_crossing_lag(winner_hist, nominal_end, 0.95),
        "winner_cross_99_lag_from_nominal_end": _first_crossing_lag(winner_hist, nominal_end, 0.99),
        "winner_tick_count": len(winner_hist),
        "loser_tick_count": len(loser_hist),
    }


def _offset_coverage(joined: pd.DataFrame, hist_dir: Path, offsets: list[int]) -> pd.DataFrame:
    rows = []
    for offset in offsets:
        matches = snapshots = 0
        for _, row in joined.iterrows():
            path = _price_path(hist_dir, int(row.match_id))
            if path is None:
                continue
            price = json.loads(path.read_text(encoding="utf-8"))
            start = int(row.start_time)
            duration = int(row.duration or price.get("duration") or 0)
            n = 0
            for leg in ("a", "b"):
                for h in price.get(f"history_{leg}") or []:
                    feature_t = int(h["t"]) - start - offset
                    if 600 <= feature_t <= duration and 0.50 <= float(h["p"]) <= 0.80:
                        n += 1
            if n:
                matches += 1
                snapshots += n
        rows.append({"fixed_offset_sec": offset, "eligible_matches": matches, "eligible_snapshots": snapshots})
    return pd.DataFrame(rows)


def _series_market_timing(hist_dir: Path) -> pd.DataFrame:
    gamma_path = hist_dir / "gamma_markets.parquet"
    if not gamma_path.exists():
        return pd.DataFrame()
    markets = pd.read_parquet(gamma_path)
    markets = markets[markets.question.astype(str).str.contains(r"-\s*Game\s*\d+\s*Winner\s*$", case=False, regex=True, na=False)].copy()
    if markets.empty or "game_start_time" not in markets:
        return pd.DataFrame()
    markets["game_start_ts"] = pd.to_datetime(markets.game_start_time, utc=True, errors="coerce", format="mixed")
    markets["event_key"] = markets.event_title.astype(str)
    grouped = markets.dropna(subset=["game_start_ts"]).groupby("event_key")
    rows = []
    for event, group in grouped:
        if len(group) < 2:
            continue
        rows.append(
            {
                "event_title": event,
                "markets": int(len(group)),
                "distinct_game_start_times": int(group.game_start_ts.nunique()),
            }
        )
    return pd.DataFrame(rows)


def _describe(series: pd.Series) -> dict:
    x = pd.to_numeric(series, errors="coerce").dropna()
    if x.empty:
        return {"n": 0}
    return {
        "n": int(len(x)),
        "mean": float(x.mean()),
        "median": float(x.median()),
        "p10": float(x.quantile(0.10)),
        "p90": float(x.quantile(0.90)),
        "min": float(x.min()),
        "max": float(x.max()),
    }


def _fmt_desc(name: str, desc: dict) -> str:
    if not desc.get("n"):
        return f"- {name}: no data"
    return (
        f"- {name}: n={desc['n']:,}, median={desc['median']:.1f}, mean={desc['mean']:.1f}, "
        f"p10={desc['p10']:.1f}, p90={desc['p90']:.1f}, range=[{desc['min']:.1f}, {desc['max']:.1f}]"
    )


def run(hist_dir: Path, out_dir: Path, offsets: list[int]) -> Path:
    joined = pd.read_parquet(hist_dir / "joined_markets.parquet")
    rows = []
    for _, row in joined.iterrows():
        path = _price_path(hist_dir, int(row.match_id))
        if path is None:
            continue
        price = json.loads(path.read_text(encoding="utf-8"))
        got = _match_row(row, price)
        if got:
            rows.append(got)
    timing = pd.DataFrame(rows)
    if timing.empty:
        raise SystemExit("No timing rows built from cached price histories.")

    coverage = _offset_coverage(joined, hist_dir, offsets)
    series = _series_market_timing(hist_dir)

    out_dir.mkdir(parents=True, exist_ok=True)
    timing.to_csv(out_dir / "match_timing.csv", index=False)
    coverage.to_csv(out_dir / "fixed_offset_coverage.csv", index=False)
    if not series.empty:
        series.to_csv(out_dir / "series_market_timing.csv", index=False)

    same_series_start = None
    if not series.empty:
        same_series_start = float((series.distinct_game_start_times == 1).mean())

    report = out_dir / "report.md"
    lines = [
        "# Historical Match Timing Audit",
        "",
        "Status: diagnostic only. Do not use price-derived timing as a backtest alignment feature.",
        "",
        "## Core Timing Fields",
        "",
        f"- joined match/market rows audited: {len(timing):,}",
        _fmt_desc("first price tick minus OpenDota start_time", _describe(timing.first_tick_minus_start)),
        _fmt_desc("last price tick minus OpenDota start_time", _describe(timing.last_tick_minus_start)),
        _fmt_desc("last price tick minus nominal end", _describe(timing.last_tick_minus_nominal_end)),
        _fmt_desc("winner price at OpenDota start_time + duration", _describe(timing.winner_price_at_nominal_end)),
        _fmt_desc("winner >=0.95 lag after nominal end", _describe(timing.winner_cross_95_lag_from_nominal_end)),
        _fmt_desc("winner >=0.99 lag after nominal end", _describe(timing.winner_cross_99_lag_from_nominal_end)),
        "",
        "## Fixed Offset Coverage",
        "",
        "| fixed offset | eligible matches | eligible snapshots |",
        "|---:|---:|---:|",
    ]
    for _, row in coverage.iterrows():
        lines.append(
            f"| {int(row.fixed_offset_sec)}s | {int(row.eligible_matches):,} | {int(row.eligible_snapshots):,} |"
        )
    lines.extend(
        [
            "",
            "## Series Market Timing",
            "",
        ]
    )
    if same_series_start is None:
        lines.append("- gamma `game_start_time` series check unavailable.")
    else:
        lines.append(
            f"- multi-map events with one shared `game_start_time`: {same_series_start * 100:.1f}%"
        )
        lines.append("- this means Gamma timing is usually series-level, not per-map horn timing.")
    lines.extend(
        [
            "",
            "## Conclusion",
            "",
            "The historical cache supports coarse, fixed-lag sanity checks. It does not support",
            "exact per-match 100-second kill-momentum alignment unless a true non-price horn",
            "timestamp is added. Estimating the horn from price and then testing against price",
            "is circular.",
            "",
            f"Wrote `{out_dir / 'match_timing.csv'}` and `{out_dir / 'fixed_offset_coverage.csv'}`.",
            "",
        ]
    )
    report.write_text("\n".join(lines), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hist-dir", type=Path, default=HIST)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--offsets", type=int, nargs="*", default=[900, 1200, 1500, 1800, 2100])
    args = parser.parse_args()
    report = run(args.hist_dir, args.out_dir, args.offsets)
    print(f"wrote {report}")


if __name__ == "__main__":
    main()
