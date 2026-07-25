"""Causal GC-detection to reconstructed-order-book reaction analysis."""

from __future__ import annotations

import argparse
import bisect
import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

import pandas as pd


DEFAULT_HORIZONS_MS = (100, 250, 500, 1000, 2000, 5000, 10000, 30000)
REACTION_ANALYSIS_VERSION = "gc_book_reaction_v1"


def detect_gc_state_events(
    side_snapshots: pd.DataFrame,
    *,
    min_networth_jump: float = 1000.0,
) -> pd.DataFrame:
    """Derive directional state events from locally observed GC snapshots.

    Event time means *first local detection*, not the unknowable server-side
    occurrence time. This distinction is preserved in ``event_time_basis`` so
    the output cannot be mislabeled as an exchange-latency measurement.
    """
    required = {
        "match_id",
        "current_game_number",
        "token_id",
        "received_monotonic_ns",
        "clock_boot_id",
        "side_is_radiant",
        "radiant_score",
        "dire_score",
        "radiant_lead",
    }
    _require_columns(side_snapshots, required, "side snapshots")
    if side_snapshots.empty:
        return pd.DataFrame()

    frame = side_snapshots.copy()
    frame["received_monotonic_ns"] = pd.to_numeric(
        frame["received_monotonic_ns"], errors="coerce"
    )
    frame = frame[
        frame["received_monotonic_ns"].notna()
        & frame["clock_boot_id"].notna()
        & frame["token_id"].notna()
    ].copy()
    if frame.empty:
        return pd.DataFrame()
    frame["clock_boot_id"] = frame["clock_boot_id"].astype(str)
    frame = frame[frame["clock_boot_id"].str.len() > 0].copy()
    frame["_is_radiant"] = frame["side_is_radiant"].map(_bool_or_none)
    frame = frame[frame["_is_radiant"].notna()].copy()
    frame["_radiant_score"] = pd.to_numeric(frame["radiant_score"], errors="coerce")
    frame["_dire_score"] = pd.to_numeric(frame["dire_score"], errors="coerce")
    frame["_radiant_lead"] = pd.to_numeric(frame["radiant_lead"], errors="coerce")
    frame["_side_score"] = frame["_radiant_score"].where(
        frame["_is_radiant"], frame["_dire_score"]
    )
    frame["_opponent_score"] = frame["_dire_score"].where(
        frame["_is_radiant"], frame["_radiant_score"]
    )
    frame["_side_networth"] = frame["_radiant_lead"].where(
        frame["_is_radiant"], -frame["_radiant_lead"]
    )
    keys = ["match_id", "current_game_number", "token_id", "clock_boot_id"]
    frame = (
        frame.sort_values(keys + ["received_monotonic_ns"], kind="stable")
        .drop_duplicates(keys + ["received_monotonic_ns"], keep="last")
        .reset_index(drop=True)
    )
    grouped = frame.groupby(keys, sort=False, dropna=False)
    frame["_side_score_delta"] = grouped["_side_score"].diff()
    frame["_opponent_score_delta"] = grouped["_opponent_score"].diff()
    frame["_side_networth_delta"] = grouped["_side_networth"].diff()

    events: list[dict[str, Any]] = []
    for row in frame.to_dict(orient="records"):
        common = {
            "match_id": row.get("match_id"),
            "current_game_number": row.get("current_game_number"),
            "market_id": row.get("market_id"),
            "token_id": str(row.get("token_id") or ""),
            "side": row.get("side"),
            "league_id": row.get("league_id"),
            "event_received_at_ns": row.get("received_at_ns"),
            "event_monotonic_ns": int(row["received_monotonic_ns"]),
            "clock_boot_id": row["clock_boot_id"],
            "game_time_sec": row.get("game_time_sec"),
            "pre_event_market_ask": row.get("book_best_ask"),
            "event_time_basis": "first_local_gc_detection",
        }
        side_kills = _positive(row.get("_side_score_delta"))
        opponent_kills = _positive(row.get("_opponent_score_delta"))
        if side_kills:
            events.append(
                _event_row(
                    common,
                    event_type="kill_for",
                    direction=1,
                    magnitude=side_kills,
                )
            )
        if opponent_kills:
            events.append(
                _event_row(
                    common,
                    event_type="kill_against",
                    direction=-1,
                    magnitude=opponent_kills,
                )
            )
        networth_delta = _float_or_none(row.get("_side_networth_delta"))
        if networth_delta is not None and abs(networth_delta) >= min_networth_jump:
            events.append(
                _event_row(
                    common,
                    event_type="networth_jump",
                    direction=1 if networth_delta > 0 else -1,
                    magnitude=abs(networth_delta),
                )
            )
    return pd.DataFrame(events)


def build_reaction_curve(
    gc_events: pd.DataFrame,
    reconstructed_books: pd.DataFrame,
    trade_events: pd.DataFrame | None = None,
    *,
    horizons_ms: Iterable[int] = DEFAULT_HORIZONS_MS,
    max_state_age_ms: int = 2000,
) -> pd.DataFrame:
    """Measure state known at each horizon without using future book values."""
    required_events = {
        "event_id",
        "token_id",
        "event_type",
        "direction",
        "event_monotonic_ns",
        "clock_boot_id",
    }
    required_books = {
        "asset_id",
        "received_monotonic_ns",
        "clock_boot_id",
        "segment_id",
        "is_valid",
        "best_bid",
        "best_ask",
        "best_bid_size",
        "best_ask_size",
    }
    _require_columns(gc_events, required_events, "GC events")
    _require_columns(reconstructed_books, required_books, "reconstructed books")
    horizons = tuple(sorted({int(value) for value in horizons_ms}))
    if not horizons or horizons[0] <= 0:
        raise ValueError("reaction horizons must be positive milliseconds")
    if gc_events.empty or reconstructed_books.empty:
        return pd.DataFrame()

    books = reconstructed_books.copy()
    books["received_monotonic_ns"] = pd.to_numeric(
        books["received_monotonic_ns"], errors="coerce"
    )
    books = books[books["received_monotonic_ns"].notna()].copy()
    book_groups = _records_by_clock_and_asset(
        books,
        asset_col="asset_id",
        time_col="received_monotonic_ns",
    )
    trade_groups = _trade_groups(trade_events)
    rows: list[dict[str, Any]] = []

    for event in gc_events.to_dict(orient="records"):
        key = (str(event.get("clock_boot_id") or ""), str(event.get("token_id") or ""))
        states = book_groups.get(key, [])
        event_ns = int(event["event_monotonic_ns"])
        baseline = _state_at_or_before(states, event_ns)
        for horizon_ms in horizons:
            target_ns = event_ns + horizon_ms * 1_000_000
            observed = _state_at_or_before(states, target_ns)
            quality_reason = _reaction_quality(
                baseline,
                observed,
                event_ns=event_ns,
                target_ns=target_ns,
                max_state_age_ms=max_state_age_ms,
            )
            valid = quality_reason == "ok"
            baseline_mid = _mid(baseline) if valid else None
            observed_mid = _mid(observed) if valid else None
            first_reprice_ms = (
                _first_reprice_ms(states, baseline, event_ns, target_ns)
                if valid
                else None
            )
            buy_volume, sell_volume = _trade_volume(
                trade_groups.get(key, []),
                start_ns=event_ns,
                end_ns=target_ns,
            )
            direction = int(event["direction"])
            row = {
                **event,
                "analysis_version": REACTION_ANALYSIS_VERSION,
                "horizon_ms": horizon_ms,
                "target_monotonic_ns": target_ns,
                "reaction_valid": valid,
                "reaction_quality_reason": quality_reason,
                "segment_id": baseline.get("segment_id") if valid else None,
                "baseline_state_monotonic_ns": (
                    int(baseline["received_monotonic_ns"]) if valid else None
                ),
                "observed_state_monotonic_ns": (
                    int(observed["received_monotonic_ns"]) if valid else None
                ),
                "baseline_best_bid": _number(baseline, "best_bid") if valid else None,
                "baseline_best_ask": _number(baseline, "best_ask") if valid else None,
                "observed_best_bid": _number(observed, "best_bid") if valid else None,
                "observed_best_ask": _number(observed, "best_ask") if valid else None,
                "baseline_mid": baseline_mid,
                "observed_mid": observed_mid,
                "mid_change": (
                    observed_mid - baseline_mid
                    if baseline_mid is not None and observed_mid is not None
                    else None
                ),
                "directional_mid_change": (
                    direction * (observed_mid - baseline_mid)
                    if baseline_mid is not None and observed_mid is not None
                    else None
                ),
                "ask_change": (
                    _number(observed, "best_ask") - _number(baseline, "best_ask")
                    if valid
                    and _number(observed, "best_ask") is not None
                    and _number(baseline, "best_ask") is not None
                    else None
                ),
                "observed_spread": _spread(observed) if valid else None,
                "observed_best_bid_size": (
                    _number(observed, "best_bid_size") if valid else None
                ),
                "observed_best_ask_size": (
                    _number(observed, "best_ask_size") if valid else None
                ),
                "first_reprice_ms": first_reprice_ms,
                "buy_trade_volume": buy_volume,
                "sell_trade_volume": sell_volume,
            }
            rows.append(row)
    return pd.DataFrame(rows)


def summarize_reaction_curve(curve: pd.DataFrame) -> dict[str, Any]:
    valid = curve[curve["reaction_valid"].map(_bool_or_none).fillna(False)].copy()
    groups: list[dict[str, Any]] = []
    if not valid.empty:
        for (event_type, horizon_ms), group in valid.groupby(
            ["event_type", "horizon_ms"], sort=True
        ):
            groups.append(
                {
                    "event_type": event_type,
                    "horizon_ms": int(horizon_ms),
                    "observations": int(len(group)),
                    "independent_matches": int(group["match_id"].nunique()),
                    "mean_directional_mid_change": _safe_mean(
                        group["directional_mid_change"]
                    ),
                    "median_directional_mid_change": _safe_median(
                        group["directional_mid_change"]
                    ),
                    "mean_ask_change": _safe_mean(group["ask_change"]),
                    "median_first_reprice_ms": _safe_median(group["first_reprice_ms"]),
                    "mean_buy_trade_volume": _safe_mean(group["buy_trade_volume"]),
                    "mean_sell_trade_volume": _safe_mean(group["sell_trade_volume"]),
                }
            )
    return {
        "analysis_version": REACTION_ANALYSIS_VERSION,
        "event_rows": int(curve["event_id"].nunique()) if not curve.empty else 0,
        "curve_rows": int(len(curve)),
        "valid_curve_rows": int(len(valid)),
        "invalid_curve_rows": int(len(curve) - len(valid)),
        "groups": groups,
    }


def run_reaction_report(
    *,
    logs_root: Path,
    horizons_ms: Iterable[int] = DEFAULT_HORIZONS_MS,
    min_networth_jump: float = 1000.0,
    max_state_age_ms: int = 2000,
) -> dict[str, Any]:
    side_snapshots = _read_parquet_dir(logs_root / "live_side_snapshots")
    books = _read_parquet_dir(logs_root / "clob_reconstructed_books")
    trades = _read_parquet_dir(logs_root / "clob_market_events", allow_missing=True)
    gc_events = detect_gc_state_events(
        side_snapshots,
        min_networth_jump=min_networth_jump,
    )
    if trades.empty:
        trade_events = None
    else:
        trade_events = trades[trades["event_type"].eq("last_trade_price")].copy()
    curve = build_reaction_curve(
        gc_events,
        books,
        trade_events,
        horizons_ms=horizons_ms,
        max_state_age_ms=max_state_age_ms,
    )
    return {
        "summary": summarize_reaction_curve(curve),
        "events": gc_events.to_dict(orient="records"),
        "curve": curve.to_dict(orient="records"),
    }


def format_reaction_report(result: dict[str, Any], output_format: str = "markdown") -> str:
    if output_format == "json":
        return json.dumps(result, indent=2, sort_keys=True, default=str)
    summary = result["summary"]
    lines = [
        "# GC-to-market reaction report",
        "",
        f"- Analysis version: `{summary['analysis_version']}`",
        f"- Detected GC events: {summary['event_rows']}",
        f"- Valid curve rows: {summary['valid_curve_rows']}",
        f"- Invalid curve rows: {summary['invalid_curve_rows']}",
        "- Event timestamp: first local GC detection, not server-side occurrence",
        "",
        "| Event | Horizon | N | Matches | Mean directional mid | Median first reprice |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for group in summary["groups"]:
        lines.append(
            "| {event_type} | {horizon_ms} ms | {observations} | "
            "{independent_matches} | {mean_directional_mid_change} | "
            "{median_first_reprice_ms} ms |".format(**group)
        )
    return "\n".join(lines) + "\n"


def add_reaction_report_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--logs-root", default="logs")
    parser.add_argument(
        "--horizons-ms",
        default=",".join(str(value) for value in DEFAULT_HORIZONS_MS),
    )
    parser.add_argument("--min-networth-jump", type=float, default=1000.0)
    parser.add_argument("--max-state-age-ms", type=int, default=2000)
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown")
    parser.add_argument("--output", default=None)


def parse_horizons_ms(value: str) -> tuple[int, ...]:
    parsed = tuple(sorted({int(part.strip()) for part in value.split(",") if part.strip()}))
    if not parsed or parsed[0] <= 0:
        raise ValueError("horizons must be positive comma-separated milliseconds")
    return parsed


def _event_row(
    common: dict[str, Any],
    *,
    event_type: str,
    direction: int,
    magnitude: float,
) -> dict[str, Any]:
    event_id = hashlib.sha256(
        "|".join(
            [
                str(common.get("match_id") or ""),
                str(common.get("current_game_number") or ""),
                str(common.get("token_id") or ""),
                str(common.get("event_monotonic_ns") or ""),
                event_type,
            ]
        ).encode("utf-8")
    ).hexdigest()
    return {
        "event_id": event_id,
        **common,
        "event_type": event_type,
        "direction": direction,
        "magnitude": float(magnitude),
    }


def _records_by_clock_and_asset(
    frame: pd.DataFrame,
    *,
    asset_col: str,
    time_col: str,
) -> dict[tuple[str, str], list[dict[str, Any]]]:
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in frame.sort_values(time_col, kind="stable").to_dict(orient="records"):
        key = (str(row.get("clock_boot_id") or ""), str(row.get(asset_col) or ""))
        if not all(key):
            continue
        groups.setdefault(key, []).append(row)
    return groups


def _trade_groups(
    trades: pd.DataFrame | None,
) -> dict[tuple[str, str], list[dict[str, Any]]]:
    if trades is None or trades.empty:
        return {}
    required = {
        "asset_id",
        "received_monotonic_ns",
        "clock_boot_id",
        "event_type",
        "side",
        "size",
    }
    _require_columns(trades, required, "trade events")
    frame = trades[trades["event_type"].eq("last_trade_price")].copy()
    frame["received_monotonic_ns"] = pd.to_numeric(
        frame["received_monotonic_ns"], errors="coerce"
    )
    frame = frame[frame["received_monotonic_ns"].notna()].copy()
    return _records_by_clock_and_asset(
        frame,
        asset_col="asset_id",
        time_col="received_monotonic_ns",
    )


def _state_at_or_before(
    states: list[dict[str, Any]], target_ns: int
) -> dict[str, Any] | None:
    if not states:
        return None
    times = [int(row["received_monotonic_ns"]) for row in states]
    index = bisect.bisect_right(times, target_ns) - 1
    return states[index] if index >= 0 else None


def _reaction_quality(
    baseline: dict[str, Any] | None,
    observed: dict[str, Any] | None,
    *,
    event_ns: int,
    target_ns: int,
    max_state_age_ms: int,
) -> str:
    if baseline is None:
        return "missing_baseline_book"
    if observed is None:
        return "missing_horizon_book"
    if not _bool_or_none(baseline.get("is_valid")):
        return f"invalid_baseline:{baseline.get('quality_reason')}"
    if not _bool_or_none(observed.get("is_valid")):
        return f"invalid_horizon:{observed.get('quality_reason')}"
    if not baseline.get("segment_id") or baseline.get("segment_id") != observed.get(
        "segment_id"
    ):
        return "segment_changed"
    baseline_age = event_ns - int(baseline["received_monotonic_ns"])
    observed_age = target_ns - int(observed["received_monotonic_ns"])
    maximum = max_state_age_ms * 1_000_000
    if baseline_age < 0 or baseline_age > maximum:
        return "stale_baseline_book"
    if observed_age < 0 or observed_age > maximum:
        return "stale_horizon_book"
    if _mid(baseline) is None or _mid(observed) is None:
        return "one_sided_book"
    return "ok"


def _first_reprice_ms(
    states: list[dict[str, Any]],
    baseline: dict[str, Any],
    event_ns: int,
    target_ns: int,
) -> float | None:
    baseline_quote = (_number(baseline, "best_bid"), _number(baseline, "best_ask"))
    segment_id = baseline.get("segment_id")
    for state in states:
        observed_ns = int(state["received_monotonic_ns"])
        if observed_ns <= event_ns:
            continue
        if observed_ns > target_ns:
            break
        if not _bool_or_none(state.get("is_valid")) or state.get("segment_id") != segment_id:
            break
        quote = (_number(state, "best_bid"), _number(state, "best_ask"))
        if quote != baseline_quote:
            return (observed_ns - event_ns) / 1_000_000.0
    return None


def _trade_volume(
    trades: list[dict[str, Any]],
    *,
    start_ns: int,
    end_ns: int,
) -> tuple[float, float]:
    buy = 0.0
    sell = 0.0
    for trade in trades:
        observed_ns = int(trade["received_monotonic_ns"])
        if observed_ns <= start_ns:
            continue
        if observed_ns > end_ns:
            break
        size = _float_or_none(trade.get("size")) or 0.0
        if str(trade.get("side") or "").upper() == "BUY":
            buy += size
        elif str(trade.get("side") or "").upper() == "SELL":
            sell += size
    return buy, sell


def _read_parquet_dir(path: Path, *, allow_missing: bool = False) -> pd.DataFrame:
    parts = sorted(path.glob("*.parquet")) if path.exists() else []
    if not parts:
        if allow_missing:
            return pd.DataFrame()
        raise FileNotFoundError(f"no parquet parts found in {path}")
    return pd.concat((pd.read_parquet(part) for part in parts), ignore_index=True)


def _require_columns(frame: pd.DataFrame, required: set[str], label: str) -> None:
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"{label} missing required columns: {missing}")


def _mid(row: dict[str, Any] | None) -> float | None:
    bid = _number(row, "best_bid")
    ask = _number(row, "best_ask")
    return (bid + ask) / 2.0 if bid is not None and ask is not None else None


def _spread(row: dict[str, Any] | None) -> float | None:
    bid = _number(row, "best_bid")
    ask = _number(row, "best_ask")
    return ask - bid if bid is not None and ask is not None else None


def _number(row: dict[str, Any] | None, key: str) -> float | None:
    return _float_or_none(row.get(key)) if row is not None else None


def _positive(value: Any) -> float | None:
    parsed = _float_or_none(value)
    return parsed if parsed is not None and parsed > 0 else None


def _float_or_none(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if pd.notna(parsed) else None


def _bool_or_none(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if value in (1, "1", "true", "True", "yes", "YES"):
        return True
    if value in (0, "0", "false", "False", "no", "NO"):
        return False
    return None


def _safe_mean(values: pd.Series) -> float | None:
    clean = pd.to_numeric(values, errors="coerce").dropna()
    return float(clean.mean()) if not clean.empty else None


def _safe_median(values: pd.Series) -> float | None:
    clean = pd.to_numeric(values, errors="coerce").dropna()
    return float(clean.median()) if not clean.empty else None
