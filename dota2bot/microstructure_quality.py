"""Quality and continuity report for maker-research source tables."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd


MICROSTRUCTURE_QUALITY_VERSION = "microstructure_quality_v2"
DEFAULT_MIN_COLLECTION_HOURS = 24.0
DEFAULT_MIN_ANALYZABLE_MAPS = 100
DEFAULT_MIN_VALID_DURATION_FRACTION = 0.95
DEFAULT_MIN_PAIRED_MAP_COVERAGE = 0.90
DEFAULT_MAX_GC_GAP_MS = 15_000.0


def build_microstructure_quality_report(
    reconstructed_books: pd.DataFrame,
    market_events: pd.DataFrame,
    game_snapshots: pd.DataFrame,
    market_metadata: pd.DataFrame,
    settled_side_snapshots: pd.DataFrame | None = None,
    connection_events: pd.DataFrame | None = None,
    *,
    min_collection_hours: float = DEFAULT_MIN_COLLECTION_HOURS,
    min_analyzable_maps: int = DEFAULT_MIN_ANALYZABLE_MAPS,
    min_valid_duration_fraction: float = DEFAULT_MIN_VALID_DURATION_FRACTION,
    min_paired_map_coverage: float = DEFAULT_MIN_PAIRED_MAP_COVERAGE,
    max_gc_gap_ms: float = DEFAULT_MAX_GC_GAP_MS,
) -> dict[str, Any]:
    _require_columns(
        reconstructed_books,
        {
            "asset_id",
            "received_monotonic_ns",
            "clock_boot_id",
            "is_valid",
            "quality_reason",
            "source_event_type",
        },
        "reconstructed books",
    )
    _require_columns(
        market_events,
        {"asset_id", "event_type", "received_monotonic_ns", "clock_boot_id"},
        "market events",
    )
    _require_columns(
        game_snapshots,
        {"match_id", "received_monotonic_ns", "clock_boot_id"},
        "game snapshots",
    )
    _require_columns(market_metadata, {"token_id"}, "market metadata")
    if min_collection_hours <= 0:
        raise ValueError("min_collection_hours must be positive")
    if min_analyzable_maps <= 0:
        raise ValueError("min_analyzable_maps must be positive")
    if not 0 < min_valid_duration_fraction <= 1:
        raise ValueError("min_valid_duration_fraction must be in (0, 1]")
    if not 0 < min_paired_map_coverage <= 1:
        raise ValueError("min_paired_map_coverage must be in (0, 1]")
    if max_gc_gap_ms <= 0:
        raise ValueError("max_gc_gap_ms must be positive")

    books = _clean_clock_rows(reconstructed_books)
    events = _clean_clock_rows(market_events)
    games = _clean_clock_rows(game_snapshots)
    metadata_tokens = {
        str(value)
        for value in market_metadata["token_id"].dropna().tolist()
        if str(value)
    }
    observed_tokens = {
        str(value) for value in books["asset_id"].dropna().tolist() if str(value)
    }
    token_rows = _token_quality(books, metadata_tokens)
    duration_total = sum(row["observed_duration_ms"] for row in token_rows)
    valid_duration = sum(row["valid_duration_ms"] for row in token_rows)
    valid_rows = (
        int(books["is_valid"].map(_bool_or_false).sum()) if not books.empty else 0
    )
    missing_clock_rows = int(
        reconstructed_books["received_monotonic_ns"].isna().sum()
        + reconstructed_books["clock_boot_id"].isna().sum()
    )
    invalid_reasons = (
        books[~books["is_valid"].map(_bool_or_false)]["quality_reason"]
        .fillna("unknown")
        .astype(str)
        .value_counts()
        .sort_index()
        .to_dict()
        if not books.empty
        else {}
    )
    event_counts = (
        events["event_type"].fillna("unknown").astype(str).value_counts().to_dict()
        if not events.empty
        else {}
    )
    gc_cadence = _gc_cadence(games)
    metadata_coverage = (
        len(observed_tokens & metadata_tokens) / len(observed_tokens)
        if observed_tokens
        else 0.0
    )
    valid_duration_fraction = (
        valid_duration / duration_total if duration_total > 0 else 0.0
    )
    valid_row_fraction = valid_rows / len(books) if len(books) else 0.0
    per_token_integrity = bool(
        token_rows
        and all(
            row["metadata_present"]
            and row["valid_duration_fraction"] >= min_valid_duration_fraction
            for row in token_rows
        )
    )
    source_integrity_ready = bool(
        len(books)
        and len(games)
        and missing_clock_rows == 0
        and metadata_coverage == 1.0
        and valid_duration_fraction >= min_valid_duration_fraction
        and per_token_integrity
    )
    collection_duration_hours = _longest_common_boot_duration_hours(books, games)
    map_rows = _analyzable_maps(
        books=books,
        games=games,
        metadata=market_metadata,
        settled=settled_side_snapshots,
        min_paired_coverage=min_paired_map_coverage,
        max_gc_gap_ms=max_gc_gap_ms,
    )
    analyzable_pairs = [row for row in map_rows if row["analyzable"]]
    analyzable_map_count = len(
        {
            (row["match_id"], row["current_game_number"])
            for row in analyzable_pairs
        }
    )
    collection_window_ready = collection_duration_hours >= min_collection_hours
    map_sample_ready = analyzable_map_count >= min_analyzable_maps
    analysis_ready = bool(
        source_integrity_ready and collection_window_ready and map_sample_ready
    )
    connection_counts: dict[str, int] = {}
    if connection_events is not None and not connection_events.empty:
        _require_columns(connection_events, {"event_type"}, "connection events")
        connection_counts = (
            connection_events["event_type"]
            .fillna("unknown")
            .astype(str)
            .value_counts()
            .sort_index()
            .to_dict()
        )
    return {
        "quality_version": MICROSTRUCTURE_QUALITY_VERSION,
        "analysis_ready": analysis_ready,
        "source_integrity_ready": source_integrity_ready,
        "collection_window_ready": collection_window_ready,
        "map_sample_ready": map_sample_ready,
        "analysis_ready_policy": {
            "book_rows_required": True,
            "game_rows_required": True,
            "missing_clock_rows_max": 0,
            "metadata_coverage_min": 1.0,
            "valid_duration_fraction_min": min_valid_duration_fraction,
            "minimum_collection_hours_single_boot": min_collection_hours,
            "minimum_analyzable_maps": min_analyzable_maps,
            "minimum_paired_map_coverage": min_paired_map_coverage,
            "maximum_gc_gap_ms": max_gc_gap_ms,
        },
        "collection_duration_hours": collection_duration_hours,
        "analyzable_map_count": analyzable_map_count,
        "analyzable_market_pair_count": len(analyzable_pairs),
        "rejected_market_pair_count": len(map_rows) - len(analyzable_pairs),
        "maps": map_rows,
        "book_state_rows": int(len(books)),
        "valid_book_state_rows": valid_rows,
        "valid_book_state_fraction": valid_row_fraction,
        "observed_duration_ms": duration_total,
        "valid_duration_ms": valid_duration,
        "valid_duration_fraction": valid_duration_fraction,
        "asset_count": len(observed_tokens),
        "clock_boot_ids": sorted(
            {
                str(value)
                for value in books["clock_boot_id"].dropna().tolist()
                if str(value)
            }
        ),
        "missing_clock_rows": missing_clock_rows,
        "metadata_token_count": len(metadata_tokens),
        "metadata_coverage": metadata_coverage,
        "invalid_reasons": invalid_reasons,
        "event_counts": event_counts,
        "connection_event_counts": connection_counts,
        "gc_cadence_ms": gc_cadence,
        "tokens": token_rows,
    }


def run_microstructure_quality_report(*, logs_root: Path) -> dict[str, Any]:
    return build_microstructure_quality_report(
        _read_parquet_dir(logs_root / "clob_reconstructed_books"),
        _read_parquet_dir(logs_root / "clob_market_events"),
        _read_parquet_dir(logs_root / "live_game_snapshots"),
        _read_parquet_dir(logs_root / "clob_market_metadata"),
        _read_parquet_dir(
            logs_root / "live_settled_side_snapshots",
            allow_missing=True,
        ),
        _read_parquet_dir(
            logs_root / "clob_connection_events",
            allow_missing=True,
        ),
    )


def format_microstructure_quality_report(
    result: dict[str, Any], output_format: str
) -> str:
    if output_format == "json":
        return json.dumps(result, indent=2, sort_keys=True, default=str)
    lines = [
        "# Microstructure quality report",
        "",
        f"- Version: `{result['quality_version']}`",
        f"- Analysis ready: **{str(result['analysis_ready']).upper()}**",
        f"- Source integrity ready: {str(result['source_integrity_ready']).upper()}",
        f"- Single-boot collection: {result['collection_duration_hours']:.2f} hours",
        f"- Strictly analyzable maps: {result['analyzable_map_count']}",
        f"- Valid state rows: {result['valid_book_state_fraction']:.2%}",
        f"- Valid observed duration: {result['valid_duration_fraction']:.2%}",
        f"- Metadata coverage: {result['metadata_coverage']:.2%}",
        f"- Missing clock fields: {result['missing_clock_rows']}",
        f"- Boot epochs: {len(result['clock_boot_ids'])}",
        "",
        "| Token | States | Valid rows | Valid duration | Metadata | Invalid reasons |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for row in result["tokens"]:
        reasons = ", ".join(
            f"{key}={value}" for key, value in row["invalid_reasons"].items()
        )
        lines.append(
            "| {asset_id} | {state_rows} | {valid_state_fraction:.2%} | "
            "{valid_duration_fraction:.2%} | {metadata_present} | {reasons} |".format(
                **row,
                reasons=reasons or "none",
            )
        )
    lines.extend(
        [
            "",
            "The readiness flag requires source integrity, a single-boot collection",
            "window, and strict analyzable-map coverage. It does not satisfy any",
            "profitability or strategy-promotion gate.",
        ]
    )
    return "\n".join(lines) + "\n"


def add_microstructure_quality_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--logs-root", default="logs")
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown")
    parser.add_argument("--output", default=None)


def _token_quality(
    books: pd.DataFrame, metadata_tokens: set[str]
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if books.empty:
        return rows
    for asset_id, group in books.groupby("asset_id", sort=True):
        ordered = group.sort_values("received_monotonic_ns", kind="stable").copy()
        ordered["_duration_ms"] = 0.0
        for _boot_id, boot_group in ordered.groupby("clock_boot_id", sort=False):
            boot_ordered = boot_group.sort_values(
                "received_monotonic_ns", kind="stable"
            )
            next_ns = boot_ordered["received_monotonic_ns"].shift(-1)
            durations = (
                next_ns - boot_ordered["received_monotonic_ns"]
            ).clip(lower=0) / 1_000_000.0
            ordered.loc[boot_ordered.index, "_duration_ms"] = durations.fillna(0)
        valid = ordered["is_valid"].map(_bool_or_false)
        observed_duration = float(ordered["_duration_ms"].fillna(0).sum())
        valid_duration = float(ordered.loc[valid, "_duration_ms"].fillna(0).sum())
        invalid_reasons = (
            ordered.loc[~valid, "quality_reason"]
            .fillna("unknown")
            .astype(str)
            .value_counts()
            .sort_index()
            .to_dict()
        )
        rows.append(
            {
                "asset_id": str(asset_id),
                "state_rows": int(len(ordered)),
                "valid_state_rows": int(valid.sum()),
                "valid_state_fraction": float(valid.mean()),
                "observed_duration_ms": observed_duration,
                "valid_duration_ms": valid_duration,
                "valid_duration_fraction": (
                    valid_duration / observed_duration
                    if observed_duration > 0
                    else float(valid.iloc[-1])
                ),
                "metadata_present": str(asset_id) in metadata_tokens,
                "invalid_reasons": invalid_reasons,
            }
        )
    return rows


def _gc_cadence(games: pd.DataFrame) -> dict[str, float | int | None]:
    intervals: list[float] = []
    if not games.empty:
        for (_boot_id, _match_id), group in games.groupby(
            ["clock_boot_id", "match_id"], sort=False
        ):
            values = (
                group["received_monotonic_ns"]
                .sort_values(kind="stable")
                .drop_duplicates()
                .to_numpy()
            )
            if len(values) > 1:
                intervals.extend(
                    float(value) / 1_000_000.0 for value in values[1:] - values[:-1]
                )
    series = pd.Series(intervals, dtype=float)
    return {
        "intervals": int(len(series)),
        "median": float(series.median()) if not series.empty else None,
        "p95": float(series.quantile(0.95)) if not series.empty else None,
        "maximum": float(series.max()) if not series.empty else None,
    }


def _longest_common_boot_duration_hours(
    books: pd.DataFrame,
    games: pd.DataFrame,
) -> float:
    durations: list[int] = []
    common_boots = set(books.get("clock_boot_id", pd.Series(dtype=str)).astype(str))
    common_boots &= set(games.get("clock_boot_id", pd.Series(dtype=str)).astype(str))
    for boot_id in common_boots:
        boot_books = books[books["clock_boot_id"].astype(str).eq(boot_id)]
        boot_games = games[games["clock_boot_id"].astype(str).eq(boot_id)]
        if boot_books.empty or boot_games.empty:
            continue
        start_ns = max(
            int(boot_books["received_monotonic_ns"].min()),
            int(boot_games["received_monotonic_ns"].min()),
        )
        end_ns = min(
            int(boot_books["received_monotonic_ns"].max()),
            int(boot_games["received_monotonic_ns"].max()),
        )
        durations.append(max(end_ns - start_ns, 0))
    return max(durations, default=0) / 3_600_000_000_000.0


def _analyzable_maps(
    *,
    books: pd.DataFrame,
    games: pd.DataFrame,
    metadata: pd.DataFrame,
    settled: pd.DataFrame | None,
    min_paired_coverage: float,
    max_gc_gap_ms: float,
) -> list[dict[str, Any]]:
    if settled is None or settled.empty:
        return []
    required_settled = {
        "match_id",
        "market_id",
        "current_game_number",
        "token_id",
        "opposing_token_id",
        "received_monotonic_ns",
        "settled_win",
        "clock_boot_id",
    }
    _require_columns(settled, required_settled, "settled side snapshots")
    _require_columns(
        games,
        {"match_id", "game_number", "clock_boot_id"},
        "game snapshots",
    )

    sides = settled.copy()
    sides["_settled"] = sides["settled_win"].map(_bool_or_none)
    sides = sides[
        sides["_settled"].notna()
        & sides["match_id"].notna()
        & sides["token_id"].notna()
        & sides["clock_boot_id"].notna()
    ].copy()
    if sides.empty:
        return []
    sides["match_id"] = sides["match_id"].astype(str)
    sides["market_id"] = sides["market_id"].astype(str)
    sides["clock_boot_id"] = sides["clock_boot_id"].astype(str)
    sides["received_monotonic_ns"] = pd.to_numeric(
        sides["received_monotonic_ns"], errors="coerce"
    )
    sides["_game_number"] = pd.to_numeric(
        sides["current_game_number"], errors="coerce"
    )
    game_rows = games.copy()
    game_rows["_game_number"] = pd.to_numeric(
        game_rows["game_number"], errors="coerce"
    )
    game_rows["match_id"] = game_rows["match_id"].astype(str)
    game_rows["clock_boot_id"] = game_rows["clock_boot_id"].astype(str)
    metadata_clean = _clean_metadata_clock_rows(metadata)
    results: list[dict[str, Any]] = []
    keys = ["match_id", "_game_number", "market_id", "clock_boot_id"]

    for key, side_group in sides.groupby(keys, sort=True, dropna=False):
        match_id, game_number, market_id, boot_id = (
            str(key[0]),
            key[1],
            str(key[2]),
            str(key[3]),
        )
        reasons: list[str] = []
        tokens = sorted(
            {
                str(value)
                for value in side_group["token_id"].dropna().tolist()
                if str(value)
            }
        )
        if len(tokens) != 2:
            reasons.append("requires_exactly_two_tokens")
        if len(tokens) == 2:
            opposing_pairs = {
                (
                    str(row.get("token_id") or ""),
                    str(row.get("opposing_token_id") or ""),
                )
                for row in side_group.to_dict(orient="records")
            }
            expected_pairs = {
                (tokens[0], tokens[1]),
                (tokens[1], tokens[0]),
            }
            if not expected_pairs <= opposing_pairs:
                reasons.append("inconsistent_opposing_token_mapping")
        matching_games = game_rows[
            game_rows["match_id"].eq(match_id)
            & game_rows["clock_boot_id"].eq(boot_id)
            & game_rows["_game_number"].eq(game_number)
        ].copy()
        matching_games = matching_games.sort_values(
            "received_monotonic_ns", kind="stable"
        )
        if len(matching_games) < 2:
            reasons.append("insufficient_gc_window")
            start_ns = end_ns = None
            gc_max_gap_ms = None
        else:
            start_ns = int(matching_games["received_monotonic_ns"].iloc[0])
            end_ns = int(matching_games["received_monotonic_ns"].iloc[-1])
            gaps = pd.to_numeric(
                matching_games["received_monotonic_ns"], errors="coerce"
            ).diff().dropna()
            gc_max_gap_ms = (
                float(gaps.max()) / 1_000_000.0 if len(gaps) else 0.0
            )
            if end_ns <= start_ns:
                reasons.append("nonpositive_gc_window")
            if gc_max_gap_ms > max_gc_gap_ms:
                reasons.append("gc_gap_exceeded")

        token_coverages: dict[str, float] = {}
        paired_coverage = 0.0
        metadata_as_of = False
        if start_ns is not None and end_ns is not None and end_ns > start_ns:
            active_sides = side_group[
                (side_group["received_monotonic_ns"] >= start_ns)
                & (side_group["received_monotonic_ns"] <= end_ns)
            ]
            active_tokens = {
                str(value)
                for value in active_sides["token_id"].dropna().tolist()
                if str(value)
            }
            if set(tokens) != active_tokens:
                reasons.append("side_mapping_outside_gc_window")
            interval_sets: list[list[tuple[int, int]]] = []
            metadata_as_of = len(tokens) == 2 and all(
                _has_metadata_as_of(
                    metadata_clean,
                    token_id=token,
                    boot_id=boot_id,
                    target_ns=start_ns,
                )
                for token in tokens
            )
            if not metadata_as_of:
                reasons.append("missing_asof_metadata")
            for token in tokens:
                token_books = books[
                    books["asset_id"].astype(str).eq(token)
                    & books["clock_boot_id"].astype(str).eq(boot_id)
                ].copy()
                intervals = _valid_intervals(
                    token_books,
                    start_ns=start_ns,
                    end_ns=end_ns,
                )
                interval_sets.append(intervals)
                token_coverages[token] = _interval_duration(intervals) / (
                    end_ns - start_ns
                )
            if len(interval_sets) == 2:
                paired = _intersect_intervals(interval_sets[0], interval_sets[1])
                paired_coverage = _interval_duration(paired) / (end_ns - start_ns)
            if paired_coverage < min_paired_coverage:
                reasons.append("paired_book_coverage_below_threshold")

        league_values = [
            str(value)
            for value in side_group.get("league_id", pd.Series(dtype=object))
            .dropna()
            .tolist()
            if str(value)
        ]
        results.append(
            {
                "match_id": match_id,
                "current_game_number": (
                    int(game_number) if pd.notna(game_number) else None
                ),
                "market_id": market_id,
                "clock_boot_id": boot_id,
                "league_id": league_values[0] if league_values else None,
                "tokens": tokens,
                "settled": True,
                "start_monotonic_ns": start_ns,
                "end_monotonic_ns": end_ns,
                "duration_ms": (
                    (end_ns - start_ns) / 1_000_000.0
                    if start_ns is not None and end_ns is not None
                    else 0.0
                ),
                "gc_max_gap_ms": gc_max_gap_ms,
                "metadata_as_of": metadata_as_of,
                "token_valid_coverage": token_coverages,
                "paired_valid_coverage": paired_coverage,
                "analyzable": not reasons,
                "rejection_reasons": sorted(set(reasons)),
            }
        )
    return results


def _valid_intervals(
    states: pd.DataFrame,
    *,
    start_ns: int,
    end_ns: int,
) -> list[tuple[int, int]]:
    if states.empty:
        return []
    ordered = states.copy()
    ordered["received_monotonic_ns"] = pd.to_numeric(
        ordered["received_monotonic_ns"], errors="coerce"
    )
    ordered = ordered[ordered["received_monotonic_ns"].notna()]
    sort_columns = ["received_monotonic_ns"]
    if "source_message_index" in ordered.columns:
        sort_columns.append("source_message_index")
    ordered = ordered.sort_values(sort_columns, kind="stable")
    baseline = ordered[ordered["received_monotonic_ns"] <= start_ns]
    if baseline.empty:
        return []
    current_valid = _bool_or_false(baseline.iloc[-1].get("is_valid"))
    cursor = start_ns
    intervals: list[tuple[int, int]] = []
    for row in ordered[
        (ordered["received_monotonic_ns"] > start_ns)
        & (ordered["received_monotonic_ns"] <= end_ns)
    ].to_dict(orient="records"):
        observed_ns = int(row["received_monotonic_ns"])
        if current_valid and observed_ns > cursor:
            intervals.append((cursor, observed_ns))
        cursor = observed_ns
        current_valid = _bool_or_false(row.get("is_valid"))
    if current_valid and cursor < end_ns:
        intervals.append((cursor, end_ns))
    return intervals


def _intersect_intervals(
    left: list[tuple[int, int]],
    right: list[tuple[int, int]],
) -> list[tuple[int, int]]:
    intersections: list[tuple[int, int]] = []
    left_index = right_index = 0
    while left_index < len(left) and right_index < len(right):
        start_ns = max(left[left_index][0], right[right_index][0])
        end_ns = min(left[left_index][1], right[right_index][1])
        if start_ns < end_ns:
            intersections.append((start_ns, end_ns))
        if left[left_index][1] <= right[right_index][1]:
            left_index += 1
        else:
            right_index += 1
    return intersections


def _interval_duration(intervals: list[tuple[int, int]]) -> int:
    return sum(max(end_ns - start_ns, 0) for start_ns, end_ns in intervals)


def _clean_metadata_clock_rows(metadata: pd.DataFrame) -> pd.DataFrame:
    required = {"received_monotonic_ns", "clock_boot_id"}
    if not required <= set(metadata.columns):
        return metadata.iloc[0:0].copy()
    clean = metadata.copy()
    clean["received_monotonic_ns"] = pd.to_numeric(
        clean["received_monotonic_ns"], errors="coerce"
    )
    return clean[
        clean["received_monotonic_ns"].notna()
        & clean["clock_boot_id"].notna()
    ].copy()


def _has_metadata_as_of(
    metadata: pd.DataFrame,
    *,
    token_id: str,
    boot_id: str,
    target_ns: int,
) -> bool:
    if metadata.empty:
        return False
    return bool(
        (
            metadata["token_id"].astype(str).eq(token_id)
            & metadata["clock_boot_id"].astype(str).eq(boot_id)
            & (metadata["received_monotonic_ns"] <= target_ns)
        ).any()
    )


def _clean_clock_rows(frame: pd.DataFrame) -> pd.DataFrame:
    clean = frame.copy()
    clean["received_monotonic_ns"] = pd.to_numeric(
        clean["received_monotonic_ns"], errors="coerce"
    )
    clean = clean[
        clean["received_monotonic_ns"].notna()
        & clean["clock_boot_id"].notna()
    ].copy()
    clean["clock_boot_id"] = clean["clock_boot_id"].astype(str)
    return clean[clean["clock_boot_id"].str.len() > 0]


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


def _bool_or_false(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return value in (1, "1", "true", "True", "yes", "YES")


def _bool_or_none(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if value in (1, "1", "true", "True", "yes", "YES"):
        return True
    if value in (0, "0", "false", "False", "no", "NO"):
        return False
    return None
