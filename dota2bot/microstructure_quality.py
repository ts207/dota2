"""Quality and continuity report for maker-research source tables."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd


MICROSTRUCTURE_QUALITY_VERSION = "microstructure_quality_v1"


def build_microstructure_quality_report(
    reconstructed_books: pd.DataFrame,
    market_events: pd.DataFrame,
    game_snapshots: pd.DataFrame,
    market_metadata: pd.DataFrame,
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
    analysis_ready = bool(
        len(books)
        and len(games)
        and missing_clock_rows == 0
        and metadata_coverage == 1.0
        and valid_duration_fraction >= 0.95
    )
    return {
        "quality_version": MICROSTRUCTURE_QUALITY_VERSION,
        "analysis_ready": analysis_ready,
        "analysis_ready_policy": {
            "book_rows_required": True,
            "game_rows_required": True,
            "missing_clock_rows_max": 0,
            "metadata_coverage_min": 1.0,
            "valid_duration_fraction_min": 0.95,
            "minimum_collection_duration_or_maps": "not_evaluated_here",
        },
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
        "gc_cadence_ms": gc_cadence,
        "tokens": token_rows,
    }


def run_microstructure_quality_report(*, logs_root: Path) -> dict[str, Any]:
    return build_microstructure_quality_report(
        _read_parquet_dir(logs_root / "clob_reconstructed_books"),
        _read_parquet_dir(logs_root / "clob_market_events"),
        _read_parquet_dir(logs_root / "live_game_snapshots"),
        _read_parquet_dir(logs_root / "clob_market_metadata"),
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
            "The readiness flag covers source integrity only. It does not satisfy the",
            "required collection-duration, independent-map, profitability, or promotion gates.",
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


def _read_parquet_dir(path: Path) -> pd.DataFrame:
    parts = sorted(path.glob("*.parquet")) if path.exists() else []
    if not parts:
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
