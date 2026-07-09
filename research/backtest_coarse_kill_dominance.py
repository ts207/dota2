"""Research-only coarse historical kill-dominance sanity check.

This is the allowed historical backtest after the exact 100-second
kill-momentum test was voided. It does not try to recover each match's horn
from price. Instead it uses a fixed late horn offset so features are read from
the past relative to the matched price, at the cost of testing only a broad,
lagged signal.

Default signal:
    side kills in trailing 600s - opponent kills in trailing 600s >= 1

Default timing:
    feature_game_time = price_timestamp - OpenDota start_time - 1800

The fixed 1800s offset is intentionally late versus the measured draft offset
distribution in PREREGISTRATION.md. This makes the check conservative and
research-only. It is not proof of the live 100-second rule.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

HIST = Path("logs/research_only/historical")
DEFAULT_OUT_DIR = HIST / "coarse_kill_dominance"


@dataclass(frozen=True)
class Config:
    hist_dir: Path
    out_dir: Path
    horn_offset_sec: int
    kill_window_sec: int
    min_feature_time_sec: int
    ask_low: float
    ask_high: float
    dominance_threshold: int
    bootstrap_draws: int
    rng_seed: int


def _norm(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum())


def _similarity(outcome: str, team: str) -> float:
    if _norm(outcome) == _norm(team):
        return 2.0
    a = {w for w in outcome.lower().split() if len(w) >= 3}
    b = {w for w in team.lower().split() if len(w) >= 3}
    return 1.0 if (a & b) else 0.0


def _radiant_leg(outcome_a: str, outcome_b: str, radiant: str, dire: str) -> str | None:
    a_rad = _similarity(outcome_a, radiant) + _similarity(outcome_b, dire)
    b_rad = _similarity(outcome_b, radiant) + _similarity(outcome_a, dire)
    if a_rad > b_rad:
        return "a"
    if b_rad > a_rad:
        return "b"
    return None


def _history_path(hist_dir: Path, match_id: int) -> Path | None:
    for subdir in ("prices_v2", "prices"):
        path = hist_dir / subdir / f"{match_id}.json"
        if path.exists():
            return path
    return None


def _kill_delta(kill_times: np.ndarray, end_times: np.ndarray, window: int) -> np.ndarray:
    kill_times = np.sort(kill_times.astype(float))
    end_count = np.searchsorted(kill_times, end_times, side="right")
    start_count = np.searchsorted(kill_times, end_times - window, side="right")
    return (end_count - start_count).astype(float)


def _rows_for_match(joined: pd.Series, detail: dict, price: dict, cfg: Config) -> list[dict]:
    start = int(detail.get("start_time") or joined.start_time)
    duration = int(detail.get("duration") or joined.duration or 0)
    kills = detail.get("kills_log") or []
    if duration <= 0 or not kills:
        return []

    rad_leg = _radiant_leg(
        str(joined.outcome_a),
        str(joined.outcome_b),
        str(joined.radiant_name),
        str(joined.dire_name),
    )
    if rad_leg is None:
        return []

    radiant_win = bool(detail["radiant_win"])
    rad_kills = np.array([k["t"] for k in kills if k.get("radiant")], dtype=float)
    dire_kills = np.array([k["t"] for k in kills if not k.get("radiant")], dtype=float)

    rows: list[dict] = []
    for leg, is_radiant in (("a", rad_leg == "a"), ("b", rad_leg == "b")):
        history = price.get(f"history_{leg}") or []
        if not history:
            continue

        wall_t = np.array([h["t"] for h in history], dtype=float)
        ask = np.array([h["p"] for h in history], dtype=float)
        feature_t = wall_t - start - cfg.horn_offset_sec
        keep = (
            (ask >= cfg.ask_low)
            & (ask <= cfg.ask_high)
            & (feature_t >= cfg.min_feature_time_sec)
            & (feature_t <= duration)
        )
        if not np.any(keep):
            continue

        wall_t = wall_t[keep]
        ask = ask[keep]
        feature_t = feature_t[keep]

        rad_delta = _kill_delta(rad_kills, feature_t, cfg.kill_window_sec)
        dire_delta = _kill_delta(dire_kills, feature_t, cfg.kill_window_sec)
        side_delta = rad_delta if is_radiant else dire_delta
        opp_delta = dire_delta if is_radiant else rad_delta
        dominance = side_delta - opp_delta
        won = radiant_win if is_radiant else (not radiant_win)

        for i in range(len(feature_t)):
            rows.append(
                {
                    "match_id": int(joined.match_id),
                    "leg": leg,
                    "side_is_radiant": bool(is_radiant),
                    "wall_time": int(wall_t[i]),
                    "day": pd.Timestamp(int(wall_t[i]), unit="s", tz="UTC").date().isoformat(),
                    "opendota_start_time": start,
                    "duration": duration,
                    "feature_game_time_sec": float(feature_t[i]),
                    "historical_price": float(ask[i]),
                    "side_kills_window": float(side_delta[i]),
                    "opp_kills_window": float(opp_delta[i]),
                    "side_kill_dominance": float(dominance[i]),
                    "signal": bool(dominance[i] >= cfg.dominance_threshold),
                    "settled_win": bool(won),
                    "leagueid": int(joined.leagueid) if pd.notna(joined.leagueid) else None,
                    "game_number": int(joined.game_number) if pd.notna(joined.game_number) else None,
                }
            )
    return rows


def _matched_difference(sig: pd.DataFrame, ctl: pd.DataFrame, edges: np.ndarray) -> float:
    num = den = 0.0
    for lo, hi in zip(edges[:-1], edges[1:]):
        s = sig[(sig.historical_price >= lo) & (sig.historical_price < hi)]
        c = ctl[(ctl.historical_price >= lo) & (ctl.historical_price < hi)]
        if len(s) == 0 or len(c) == 0:
            continue
        num += len(s) * (s.settled_win.mean() - c.settled_win.mean())
        den += len(s)
    return num / den if den else np.nan


def _bootstrap_matched_difference(df: pd.DataFrame, cfg: Config) -> tuple[float, float, float, int]:
    sig = df[df.signal]
    ctl = df[~df.signal]
    if sig.empty or ctl.empty:
        return np.nan, np.nan, np.nan, 0

    edges = np.quantile(df.historical_price, np.linspace(0, 1, 11))
    edges[-1] += 1e-9
    point = _matched_difference(sig, ctl, edges)

    rng = np.random.default_rng(cfg.rng_seed)
    days = sorted(df.day.dropna().unique())
    sig_by = {d: g for d, g in sig.groupby("day")}
    ctl_by = {d: g for d, g in ctl.groupby("day")}
    draws: list[float] = []
    for _ in range(cfg.bootstrap_draws):
        pick = rng.choice(days, size=len(days), replace=True)
        sp = [sig_by[d] for d in pick if d in sig_by]
        cp = [ctl_by[d] for d in pick if d in ctl_by]
        if not sp or not cp:
            continue
        val = _matched_difference(pd.concat(sp, ignore_index=True), pd.concat(cp, ignore_index=True), edges)
        if np.isfinite(val):
            draws.append(float(val))

    if not draws:
        return point, np.nan, np.nan, 0
    arr = np.asarray(draws)
    return point, float(np.percentile(arr, 2.5)), float((arr <= 0).mean()), len(draws)


def _summary_rows(df: pd.DataFrame, first_signal: pd.DataFrame, first_control: pd.DataFrame) -> list[dict]:
    rows: list[dict] = []
    for name, frame in (
        ("snapshot_signal", df[df.signal]),
        ("snapshot_control", df[~df.signal]),
        ("first_signal", first_signal),
        ("first_control", first_control),
    ):
        if frame.empty:
            rows.append({"arm": name, "rows": 0})
            continue
        rows.append(
            {
                "arm": name,
                "rows": int(len(frame)),
                "matches": int(frame.match_id.nunique()),
                "days": int(frame.day.nunique()),
                "win_rate": float(frame.settled_win.mean()),
                "avg_price": float(frame.historical_price.mean()),
                "edge_vs_price": float(frame.settled_win.mean() - frame.historical_price.mean()),
                "pseudo_pnl_per_share": float((frame.settled_win.astype(float) - frame.historical_price).mean()),
                "avg_side_kill_dominance": float(frame.side_kill_dominance.mean()),
            }
        )
    return rows


def _format_pct(x: float) -> str:
    return "NA" if pd.isna(x) else f"{100 * x:.1f}%"


def _format_num(x: float, digits: int = 4) -> str:
    return "NA" if pd.isna(x) else f"{x:+.{digits}f}"


def _write_report(
    df: pd.DataFrame,
    first_signal: pd.DataFrame,
    first_control: pd.DataFrame,
    summary: pd.DataFrame,
    cfg: Config,
) -> Path:
    point, lb, p_le_zero, draws = _bootstrap_matched_difference(df, cfg)
    report = cfg.out_dir / "report.md"
    lines = [
        "# Coarse Historical Kill-Dominance Backtest",
        "",
        "Status: research-only sanity check. This is not the exact 100-second live rule.",
        "",
        "## Configuration",
        "",
        f"- fixed horn offset: {cfg.horn_offset_sec}s after OpenDota `start_time`",
        f"- kill window: trailing {cfg.kill_window_sec}s",
        f"- minimum feature game time: {cfg.min_feature_time_sec}s",
        f"- ask band: [{cfg.ask_low:.2f}, {cfg.ask_high:.2f}]",
        f"- signal: side kills minus opponent kills in window >= {cfg.dominance_threshold}",
        "- price source: Polymarket `prices-history` single price, not a book",
        "",
        "## Snapshot Matched Contrast",
        "",
        f"- eligible rows: {len(df):,}",
        f"- matches: {df.match_id.nunique():,}",
        f"- days: {df.day.nunique():,}",
        f"- matched win-rate difference: {_format_num(point)}",
        f"- 97.5% day-clustered lower bound: {_format_num(lb)}",
        f"- P(diff <= 0): {'NA' if pd.isna(p_le_zero) else f'{p_le_zero:.4f}'}",
        f"- bootstrap draws: {draws:,}",
        "",
        "## Arms",
        "",
        "| arm | rows | matches | win | avg price | edge vs price | avg kill dom |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for _, row in summary.iterrows():
        lines.append(
            "| {arm} | {rows:,} | {matches} | {win} | {price:.4f} | {edge} | {dom:.2f} |".format(
                arm=row["arm"],
                rows=int(row.get("rows", 0)),
                matches=int(row.get("matches", 0)) if pd.notna(row.get("matches")) else 0,
                win=_format_pct(row.get("win_rate")),
                price=float(row.get("avg_price")) if pd.notna(row.get("avg_price")) else float("nan"),
                edge=_format_num(row.get("edge_vs_price")),
                dom=float(row.get("avg_side_kill_dominance")) if pd.notna(row.get("avg_side_kill_dominance")) else float("nan"),
            )
        )
    lines.extend(
        [
            "",
            "## Interpretation",
            "",
            "A pass here only says broad, lagged kill dominance is plausible. It does not validate the",
            "live `side_kill_mom >= 1` 100-second rule because the historical data still lacks a true",
            "non-price wall-clock game-horn timestamp.",
            "",
            "The `first_signal` rows are pseudo-trades: the first signal per match/side,",
            "settled against the final map result. They are not executable PnL because historical",
            "`prices-history` has no bid, ask, size, or order book.",
            "",
            f"Wrote `{cfg.out_dir / 'snapshots.parquet'}` and first-arm parquet outputs.",
            "",
        ]
    )
    report.write_text("\n".join(lines), encoding="utf-8")
    return report


def run(cfg: Config) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, Path]:
    joined = pd.read_parquet(cfg.hist_dir / "joined_markets.parquet")
    rows: list[dict] = []
    used = skipped = 0
    missing_price = missing_detail = 0

    for _, joined_row in joined.iterrows():
        match_id = int(joined_row.match_id)
        detail_path = cfg.hist_dir / "match_details" / f"{match_id}.json"
        price_path = _history_path(cfg.hist_dir, match_id)
        if not detail_path.exists():
            missing_detail += 1
            skipped += 1
            continue
        if price_path is None:
            missing_price += 1
            skipped += 1
            continue
        detail = json.loads(detail_path.read_text(encoding="utf-8"))
        price = json.loads(price_path.read_text(encoding="utf-8"))
        got = _rows_for_match(joined_row, detail, price, cfg)
        if got:
            rows.extend(got)
            used += 1
        else:
            skipped += 1

    df = pd.DataFrame(rows)
    cfg.out_dir.mkdir(parents=True, exist_ok=True)
    if df.empty:
        raise SystemExit("No eligible rows. Try a smaller --horn-offset-sec or wider ask band.")

    df = df.sort_values(["match_id", "leg", "wall_time"]).reset_index(drop=True)
    first_signal = (
        df[df.signal]
        .drop_duplicates(["match_id", "leg"], keep="first")
        .reset_index(drop=True)
    )
    first_control = (
        df[~df.signal]
        .drop_duplicates(["match_id", "leg"], keep="first")
        .reset_index(drop=True)
    )
    summary = pd.DataFrame(_summary_rows(df, first_signal, first_control))

    df.to_parquet(cfg.out_dir / "snapshots.parquet", index=False)
    first_signal.to_parquet(cfg.out_dir / "first_signal_by_exposure.parquet", index=False)
    first_control.to_parquet(cfg.out_dir / "first_control_by_exposure.parquet", index=False)
    summary.to_csv(cfg.out_dir / "summary.csv", index=False)
    metadata = {
        "used_matches": used,
        "skipped_matches": skipped,
        "missing_detail": missing_detail,
        "missing_price": missing_price,
        "config": {
            "horn_offset_sec": cfg.horn_offset_sec,
            "kill_window_sec": cfg.kill_window_sec,
            "min_feature_time_sec": cfg.min_feature_time_sec,
            "ask_low": cfg.ask_low,
            "ask_high": cfg.ask_high,
            "dominance_threshold": cfg.dominance_threshold,
            "bootstrap_draws": cfg.bootstrap_draws,
            "rng_seed": cfg.rng_seed,
        },
    }
    (cfg.out_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    report = _write_report(df, first_signal, first_control, summary, cfg)
    return df, first_signal, first_control, summary, report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hist-dir", type=Path, default=HIST)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--horn-offset-sec", type=int, default=1800)
    parser.add_argument("--kill-window-sec", type=int, default=600)
    parser.add_argument("--min-feature-time-sec", type=int, default=600)
    parser.add_argument("--ask-low", type=float, default=0.50)
    parser.add_argument("--ask-high", type=float, default=0.80)
    parser.add_argument("--dominance-threshold", type=int, default=1)
    parser.add_argument("--bootstrap-draws", type=int, default=4000)
    parser.add_argument("--rng-seed", type=int, default=20260710)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    cfg = Config(
        hist_dir=args.hist_dir,
        out_dir=args.out_dir,
        horn_offset_sec=args.horn_offset_sec,
        kill_window_sec=args.kill_window_sec,
        min_feature_time_sec=args.min_feature_time_sec,
        ask_low=args.ask_low,
        ask_high=args.ask_high,
        dominance_threshold=args.dominance_threshold,
        bootstrap_draws=args.bootstrap_draws,
        rng_seed=args.rng_seed,
    )
    df, first_signal, first_control, summary, report = run(cfg)
    print(f"eligible snapshots={len(df):,} matches={df.match_id.nunique():,} days={df.day.nunique():,}")
    print(f"first signal exposures={len(first_signal):,} first control exposures={len(first_control):,}")
    print(summary.to_string(index=False))
    print(f"wrote {report}")


if __name__ == "__main__":
    main()
