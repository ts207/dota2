"""Deterministic audit and certification for the embedded research datasets.

The source archives are historical evidence and are never edited in place.
This module produces two narrower artifacts:

* a canonical state stream plus a certified historical taker subset; and
* a manifested archive containing the legacy live REST top-of-book table.

Neither artifact is maker-grade or confirmatory evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import tempfile
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pandas as pd


CERTIFICATION_VERSION = "historical_dataset_certification_v1"
CERTIFIED_ARCHIVE_NAME = "certified_research_dataset_v1.zip"
LIVE_ARCHIVE_NAME = "live_settled_top_of_book_20260721.zip"

CLEAN_ARCHIVE_NAME = "clean_executable_backtest_dataset_20260623.zip"
PATTERN_ARCHIVE_NAME = "pattern_discovery_dataset_20260623.zip"
LEGACY_LIVE_ARCHIVE_NAME = "testable_data.zip"

CLEAN_MEMBER = "clean_executable_backtest_dataset/clean_backtest_side_snapshots.parquet"
PATTERN_MEMBER = "pattern_discovery_dataset/pattern_snapshots.parquet"
LEGACY_LIVE_MEMBER = "logs/live_settled_side_snapshots/latest.parquet"
LIVE_MEMBER = "live_settled_top_of_book_20260721/live_settled_side_snapshots.parquet"

CANONICAL_DIR = "certified_research_dataset_v1"
CANONICAL_PATTERN_MEMBER = f"{CANONICAL_DIR}/canonical_pattern_snapshots.parquet"
CANONICAL_PATTERN_REJECT_MEMBER = f"{CANONICAL_DIR}/canonical_pattern_rejects.parquet"
CERTIFIED_TAKER_MEMBER = f"{CANONICAL_DIR}/certified_historical_taker_snapshots.parquet"
TAKER_REJECT_MEMBER = f"{CANONICAL_DIR}/historical_taker_rejects.parquet"
CERTIFIED_MARKETS_MEMBER = f"{CANONICAL_DIR}/certified_markets.parquet"
CERTIFIED_OUTCOMES_MEMBER = f"{CANONICAL_DIR}/certified_outcomes.parquet"
AUDIT_MEMBER = f"{CANONICAL_DIR}/source_audit.json"
MANIFEST_MEMBER = f"{CANONICAL_DIR}/manifest.json"
README_MEMBER = f"{CANONICAL_DIR}/README.md"

TAKER_THRESHOLDS = {
    "max_book_age_ms": 5_000.0,
    "max_spread": 0.10,
    "min_ask_size": 100.0,
    "max_source_update_age_sec": 30.0,
}

PATTERN_REQUIRED_COLUMNS = {
    "match_id",
    "received_at_utc",
    "received_at_ns",
    "game_time_sec",
    "radiant_score",
    "dire_score",
    "radiant_win",
    "source_file",
}

TAKER_REQUIRED_COLUMNS = {
    "match_id",
    "market_id",
    "condition_id",
    "label_market_bucket",
    "side",
    "token_id",
    "yes_token_id",
    "no_token_id",
    "received_at_utc",
    "received_at_ns",
    "game_time_sec",
    "book_received_at_utc",
    "book_received_at_ns",
    "book_age_ms",
    "book_best_bid",
    "book_best_ask",
    "book_ask_size",
    "book_spread",
    "settled_win",
    "radiant_win",
    "source_update_age_sec",
}

PATTERN_CRITICAL_FIELDS = (
    "game_time_sec",
    "radiant_score",
    "dire_score",
    "radiant_win",
)

PATTERN_SOURCE_PRIORITY = {
    "logs/raw_snapshots.csv": 0,
    "raw_snapshots.csv": 1,
    "rich_context.csv": 2,
    "backfill": 3,
}

TAKER_REASON_PRIORITY = (
    "not_map_winner",
    "missing_required_value",
    "ambiguous_contract_mapping",
    "conflicting_settlement",
    "duplicate_event_side_grain",
    "future_book",
    "book_too_old",
    "invalid_two_sided_book",
    "spread_too_wide",
    "insufficient_ask_depth",
    "negative_game_clock",
    "invalid_source_age",
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json_bytes(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, indent=2, sort_keys=True, default=_json_default) + "\n").encode("utf-8")


def _json_default(value: Any) -> Any:
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        if math.isnan(float(value)):
            return None
        return float(value)
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    raise TypeError(f"not JSON serializable: {type(value)!r}")


def _validate_member_name(name: str) -> None:
    path = Path(name)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"unsafe archive member: {name}")


def _read_member_bytes(archive: Path, member: str) -> bytes:
    if not archive.exists():
        raise FileNotFoundError(f"missing dataset archive: {archive}")
    _validate_member_name(member)
    with zipfile.ZipFile(archive) as source:
        bad_member = source.testzip()
        if bad_member is not None:
            raise ValueError(f"corrupt ZIP member in {archive}: {bad_member}")
        try:
            return source.read(member)
        except KeyError as exc:
            raise FileNotFoundError(f"missing {member!r} in {archive}") from exc


def _read_parquet_member(archive: Path, member: str) -> pd.DataFrame:
    with tempfile.TemporaryDirectory(prefix="dota2-parquet-read-") as tmp:
        path = Path(tmp) / "table.parquet"
        path.write_bytes(_read_member_bytes(archive, member))
        return pd.read_parquet(path)


def _require_columns(frame: pd.DataFrame, required: set[str], label: str) -> None:
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"{label} is missing required columns: {', '.join(missing)}")


def _normal_text(series: pd.Series) -> pd.Series:
    return series.astype("string").fillna("").str.strip()


def _utc(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series, utc=True, errors="coerce")


def _numeric(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce")


def _safe_bool(series: pd.Series) -> pd.Series:
    if pd.api.types.is_bool_dtype(series.dtype):
        return series.astype("boolean")
    normalized = _normal_text(series).str.lower()
    return normalized.map({"true": True, "false": False, "1": True, "0": False}).astype("boolean")


def _duplicate_metrics(frame: pd.DataFrame, key: list[str]) -> dict[str, Any]:
    if not set(key).issubset(frame.columns):
        return {"key": key, "available": False}
    duplicated = frame.duplicated(key, keep=False)
    groups = frame.loc[duplicated, key].drop_duplicates()
    return {
        "key": key,
        "available": True,
        "duplicate_groups": int(len(groups)),
        "affected_rows": int(duplicated.sum()),
        "affected_row_rate": float(duplicated.mean()) if len(frame) else 0.0,
    }


def _clock_metrics(frame: pd.DataFrame) -> dict[str, Any]:
    required = {"match_id", "received_at_utc", "game_time_sec"}
    if not required.issubset(frame.columns):
        return {"available": False}
    state = frame.loc[:, sorted(required)].copy()
    state["_received_at"] = _utc(state["received_at_utc"])
    state["game_time_sec"] = _numeric(state["game_time_sec"])
    state = state.dropna(subset=["match_id", "_received_at", "game_time_sec"])
    state = state.drop_duplicates(["match_id", "_received_at", "game_time_sec"])
    state = state.sort_values(["match_id", "_received_at", "game_time_sec"], kind="stable")
    delta = state.groupby("match_id", sort=False)["game_time_sec"].diff()
    regressions = delta.lt(0)
    return {
        "available": True,
        "regressions": int(regressions.sum()),
        "affected_matches": int(state.loc[regressions, "match_id"].nunique()),
        "largest_regression_sec": float(-delta.loc[regressions].min()) if regressions.any() else 0.0,
    }


def _ambiguous_identifier_metrics(frame: pd.DataFrame, column: str) -> dict[str, Any]:
    if column not in frame.columns or "match_id" not in frame.columns:
        return {"column": column, "available": False}
    values = _normal_text(frame[column])
    usable = frame.loc[values.ne("")].copy()
    if usable.empty:
        return {
            "column": column,
            "available": True,
            "ambiguous_values": 0,
            "affected_rows": 0,
        }
    counts = usable.groupby(column, dropna=False)["match_id"].nunique()
    ambiguous = set(counts[counts.gt(1)].index)
    return {
        "column": column,
        "available": True,
        "ambiguous_values": int(len(ambiguous)),
        "affected_rows": int(usable[column].isin(ambiguous).sum()),
    }


def _settlement_metrics(frame: pd.DataFrame) -> dict[str, Any]:
    required = {"match_id", "token_id", "settled_win", "radiant_win"}
    if not required.issubset(frame.columns):
        return {"available": False}
    copy = frame.copy()
    copy["_settled"] = _safe_bool(copy["settled_win"])
    copy["_radiant"] = _safe_bool(copy["radiant_win"])
    token_conflict = copy.groupby(["match_id", "token_id"], dropna=False)["_settled"].nunique(dropna=True).gt(1)
    match_conflict = copy.groupby("match_id", dropna=False)["_radiant"].nunique(dropna=True).gt(1)
    return {
        "available": True,
        "conflicting_match_token_pairs": int(token_conflict.sum()),
        "conflicting_matches": int(match_conflict.sum()),
    }


def _future_book_metrics(frame: pd.DataFrame) -> dict[str, Any]:
    required = {"received_at_utc", "book_received_at_utc", "book_age_ms"}
    if not required.issubset(frame.columns):
        return {"available": False}
    received = _utc(frame["received_at_utc"])
    book_received = _utc(frame["book_received_at_utc"])
    declared_age = _numeric(frame["book_age_ms"])
    future = declared_age.lt(0) | book_received.gt(received)
    return {
        "available": True,
        "future_book_rows": int(future.fillna(False).sum()),
        "future_book_rate": float(future.fillna(False).mean()) if len(frame) else 0.0,
    }


def _timestamp_offset_metrics(frame: pd.DataFrame) -> dict[str, Any]:
    if not {"received_at_utc", "received_at_ns"}.issubset(frame.columns):
        return {"available": False}
    parsed = _utc(frame["received_at_utc"])
    parsed_ns = parsed.dt.as_unit("ns").astype("int64", errors="ignore")
    source_ns = _numeric(frame["received_at_ns"])
    delta_ms = (source_ns - parsed_ns).abs() / 1_000_000.0
    finite = delta_ms[np.isfinite(delta_ms)]
    if finite.empty:
        return {"available": True, "rows": 0}
    return {
        "available": True,
        "rows": int(len(finite)),
        "median_abs_offset_ms": float(finite.median()),
        "p95_abs_offset_ms": float(finite.quantile(0.95)),
        "max_abs_offset_ms": float(finite.max()),
        "over_1s_rows": int(finite.gt(1_000).sum()),
    }


def _pattern_duplicate_conflicts(frame: pd.DataFrame) -> dict[str, Any]:
    key = ["match_id", "received_at_utc"]
    if not set(key).issubset(frame.columns):
        return {"available": False}
    duplicated = frame[frame.duplicated(key, keep=False)]
    conflicts: dict[str, int] = {}
    for column in PATTERN_CRITICAL_FIELDS:
        if column not in duplicated.columns:
            continue
        count = duplicated.groupby(key, dropna=False)[column].nunique(dropna=True).gt(1).sum()
        conflicts[column] = int(count)
    return {
        "available": True,
        "duplicate_groups": int(duplicated[key].drop_duplicates().shape[0]),
        "affected_rows": int(len(duplicated)),
        "critical_conflict_groups": conflicts,
        "total_critical_conflict_groups": int(sum(conflicts.values())),
    }


def _frame_profile(frame: pd.DataFrame, *, label: str) -> dict[str, Any]:
    profile: dict[str, Any] = {
        "label": label,
        "rows": int(len(frame)),
        "columns": int(len(frame.columns)),
    }
    for column in ("match_id", "market_id", "token_id", "league_id"):
        if column in frame.columns:
            profile[f"unique_{column}"] = int(frame[column].nunique(dropna=True))
            profile[f"{column}_null_rate"] = float(frame[column].isna().mean())
    if "received_at_utc" in frame.columns:
        received = _utc(frame["received_at_utc"])
        profile["received_at_min"] = received.min()
        profile["received_at_max"] = received.max()
        profile["invalid_received_at_rows"] = int(received.isna().sum())
    return profile


def audit_source_frames(
    clean: pd.DataFrame,
    pattern: pd.DataFrame,
    live: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Audit source frames without mutating or silently repairing them."""

    _require_columns(clean, TAKER_REQUIRED_COLUMNS, "clean executable source")
    _require_columns(pattern, PATTERN_REQUIRED_COLUMNS, "pattern source")

    clean_checks = {
        "event_side_grain": _duplicate_metrics(clean, ["match_id", "side", "received_at_ns"]),
        "token_grain": _duplicate_metrics(clean, ["match_id", "token_id", "received_at_ns"]),
        "clock": _clock_metrics(clean),
        "market_id_mapping": _ambiguous_identifier_metrics(clean, "market_id"),
        "condition_id_mapping": _ambiguous_identifier_metrics(clean, "condition_id"),
        "token_id_mapping": _ambiguous_identifier_metrics(clean, "token_id"),
        "settlement": _settlement_metrics(clean),
        "future_books": _future_book_metrics(clean),
        "timestamp_offsets": _timestamp_offset_metrics(clean),
    }
    pattern_checks = {
        "state_grain": _duplicate_metrics(pattern, ["match_id", "received_at_utc"]),
        "duplicate_conflicts": _pattern_duplicate_conflicts(pattern),
        "clock": _clock_metrics(pattern),
        "timestamp_offsets": _timestamp_offset_metrics(pattern),
    }

    critical_failures: list[str] = []
    if clean_checks["event_side_grain"].get("duplicate_groups", 0):
        critical_failures.append("clean_duplicate_event_side_grain")
    if clean_checks["clock"].get("regressions", 0):
        critical_failures.append("clean_game_clock_regression")
    for name in ("market_id_mapping", "condition_id_mapping", "token_id_mapping"):
        if clean_checks[name].get("ambiguous_values", 0):
            critical_failures.append(f"clean_{name}_ambiguous")
    settlement = clean_checks["settlement"]
    if settlement.get("conflicting_match_token_pairs", 0) or settlement.get("conflicting_matches", 0):
        critical_failures.append("clean_conflicting_settlement")
    if clean_checks["future_books"].get("future_book_rows", 0):
        critical_failures.append("clean_future_book")
    if pattern_checks["state_grain"].get("duplicate_groups", 0):
        critical_failures.append("pattern_duplicate_state_grain")
    if pattern_checks["clock"].get("regressions", 0):
        critical_failures.append("pattern_game_clock_regression")
    if pattern_checks["duplicate_conflicts"].get("total_critical_conflict_groups", 0):
        critical_failures.append("pattern_duplicate_state_conflict")

    audit: dict[str, Any] = {
        "audit_version": CERTIFICATION_VERSION,
        "source_passed": not critical_failures,
        "critical_failures": critical_failures,
        "clean": {
            "profile": _frame_profile(clean, label="clean_executable_source"),
            "checks": clean_checks,
        },
        "pattern": {
            "profile": _frame_profile(pattern, label="pattern_source"),
            "checks": pattern_checks,
        },
    }
    if live is not None:
        live_checks = {
            "event_side_grain": _duplicate_metrics(live, ["match_id", "side", "received_at_ns"]),
            "token_grain": _duplicate_metrics(live, ["match_id", "token_id", "received_at_ns"]),
            "clock": _clock_metrics(live),
            "market_id_mapping": _ambiguous_identifier_metrics(live, "market_id"),
            "condition_id_mapping": _ambiguous_identifier_metrics(live, "condition_id"),
            "token_id_mapping": _ambiguous_identifier_metrics(live, "token_id"),
            "settlement": _settlement_metrics(live),
            "future_books": _future_book_metrics(live),
            "timestamp_offsets": _timestamp_offset_metrics(live),
        }
        audit["live_top_of_book"] = {
            "profile": _frame_profile(live, label="legacy_live_settled_top_of_book"),
            "checks": live_checks,
            "maker_grade": False,
            "limitations": [
                "REST/top-of-book observations only",
                "no full-depth queue state",
                "no trade-through or cancellation attribution",
                "no boot-scoped monotonic receive clock",
            ],
        }
    return audit


def _source_rank(series: pd.Series) -> pd.Series:
    return series.map(PATTERN_SOURCE_PRIORITY).fillna(99).astype("int64")


def _group_conflict_fields(frame: pd.DataFrame, key: list[str], columns: Iterable[str]) -> pd.Series:
    index = frame.groupby(key, dropna=False, sort=False).size().index
    result: dict[Any, list[str]] = {group_key: [] for group_key in index}
    for column in columns:
        if column not in frame.columns:
            continue
        counts = frame.groupby(key, dropna=False, sort=False)[column].nunique(dropna=True)
        for group_key in counts[counts.gt(1)].index:
            result[group_key].append(column)
    return pd.Series(
        {group_key: "|".join(sorted(fields)) for group_key, fields in result.items()},
        name="canonical_conflict_fields",
    )


def _assign_clock_segments(
    frame: pd.DataFrame,
    *,
    match_column: str = "match_id",
    time_column: str = "received_at_utc",
    clock_column: str = "game_time_sec",
) -> pd.DataFrame:
    result = frame.copy()
    result["clock_segment_id"] = 0
    result["clock_regression_sec"] = 0.0
    result["clock_segment_start"] = False

    for _, indices in result.groupby(match_column, sort=False).groups.items():
        ordered = result.loc[list(indices)].sort_values(time_column, kind="stable")
        segment = 0
        previous_clock: float | None = None
        first = True
        for index, value in ordered[clock_column].items():
            numeric = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
            regression = 0.0
            if pd.notna(numeric):
                current = float(numeric)
                if previous_clock is not None and current < previous_clock:
                    segment += 1
                    regression = previous_clock - current
                previous_clock = current
            result.at[index, "clock_segment_id"] = segment
            result.at[index, "clock_regression_sec"] = regression
            result.at[index, "clock_segment_start"] = first or regression > 0
            first = False
    result["clock_segment_id"] = result["clock_segment_id"].astype("int64")
    return result


def canonicalize_pattern_snapshots(pattern: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Coalesce complementary duplicate state rows and segment clock resets."""

    _require_columns(pattern, PATTERN_REQUIRED_COLUMNS, "pattern source")
    source = pattern.copy()
    source["_source_row_number"] = np.arange(len(source), dtype=np.int64)
    source["received_at_utc"] = _utc(source["received_at_utc"])
    source["_source_rank"] = _source_rank(source["source_file"])
    source["_source_received_at_ns"] = _numeric(source["received_at_ns"])

    invalid_key = source["match_id"].isna() | source["received_at_utc"].isna()
    key_rejects = source.loc[invalid_key].copy()
    source = source.loc[~invalid_key].copy()
    key = ["match_id", "received_at_utc"]

    source = source.sort_values(key + ["_source_rank", "_source_row_number"], kind="stable")
    merge_columns = [
        column
        for column in source.columns
        if column not in {*key, "_source_rank", "_source_row_number", "_source_received_at_ns"}
    ]
    conflict_columns = [
        column
        for column in merge_columns
        if column not in {"received_at_ns", "source_file"}
    ]
    conflicts = _group_conflict_fields(source, key, conflict_columns)

    canonical = source.groupby(key, as_index=False, dropna=False, sort=False)[merge_columns].first()
    sources = (
        source.groupby(key, dropna=False, sort=False)["source_file"]
        .agg(lambda values: "|".join(sorted(set(_normal_text(values)))))
        .rename("canonical_source_files")
        .reset_index()
    )
    source_counts = (
        source.groupby(key, dropna=False, sort=False)
        .size()
        .rename("canonical_source_row_count")
        .reset_index()
    )
    ns_bounds = (
        source.groupby(key, dropna=False, sort=False)["_source_received_at_ns"]
        .agg(["min", "max"])
        .rename(columns={"min": "source_received_at_ns_min", "max": "source_received_at_ns_max"})
        .reset_index()
    )
    conflict_frame = conflicts.rename_axis(key).reset_index()
    canonical = canonical.merge(sources, on=key, how="left", validate="one_to_one")
    canonical = canonical.merge(source_counts, on=key, how="left", validate="one_to_one")
    canonical = canonical.merge(ns_bounds, on=key, how="left", validate="one_to_one")
    canonical = canonical.merge(conflict_frame, on=key, how="left", validate="one_to_one")
    canonical["canonical_conflict_fields"] = canonical["canonical_conflict_fields"].fillna("")
    canonical["source_received_at_ns_spread"] = (
        canonical["source_received_at_ns_max"] - canonical["source_received_at_ns_min"]
    )
    canonical["received_at_ns"] = canonical["received_at_utc"].dt.as_unit("ns").astype("int64")
    canonical["timestamp_semantics"] = "parsed_received_at_utc"

    if "radiant_lead" in canonical.columns and "net_worth_diff" in canonical.columns:
        canonical["radiant_lead"] = _numeric(canonical["radiant_lead"]).fillna(
            _numeric(canonical["net_worth_diff"])
        )
        canonical["net_worth_diff"] = _numeric(canonical["net_worth_diff"]).fillna(
            _numeric(canonical["radiant_lead"])
        )
    if {"radiant_score", "dire_score"}.issubset(canonical.columns):
        canonical["score_margin_radiant"] = _numeric(canonical["radiant_score"]) - _numeric(
            canonical["dire_score"]
        )
        canonical["abs_score_margin"] = canonical["score_margin_radiant"].abs()
    if "radiant_lead" in canonical.columns:
        canonical["radiant_net_worth_lead"] = _numeric(canonical["radiant_lead"])
        canonical["abs_net_worth_lead"] = canonical["radiant_net_worth_lead"].abs()

    missing_critical = pd.Series(False, index=canonical.index)
    for column in PATTERN_CRITICAL_FIELDS:
        missing = canonical[column].isna()
        missing_critical |= missing
    critical_conflicts = canonical["canonical_conflict_fields"].str.split("|").map(
        lambda fields: bool(set(fields) & set(PATTERN_CRITICAL_FIELDS))
    )
    canonical["canonical_rejection_reasons"] = ""
    canonical.loc[missing_critical, "canonical_rejection_reasons"] = "missing_critical_state"
    canonical.loc[critical_conflicts, "canonical_rejection_reasons"] = canonical.loc[
        critical_conflicts, "canonical_rejection_reasons"
    ].map(lambda value: f"{value}|conflicting_critical_state".strip("|"))

    canonical = _assign_clock_segments(canonical)
    canonical["canonical_row_id"] = [
        hashlib.sha256(f"{match_id}|{received.isoformat()}".encode("utf-8")).hexdigest()
        for match_id, received in zip(canonical["match_id"], canonical["received_at_utc"], strict=True)
    ]

    rejected = canonical.loc[canonical["canonical_rejection_reasons"].ne("")].copy()
    valid = canonical.loc[canonical["canonical_rejection_reasons"].eq("")].copy()
    valid = valid.drop(columns=["canonical_rejection_reasons"])

    if not key_rejects.empty:
        key_rejects = key_rejects.assign(canonical_rejection_reasons="invalid_canonical_key")
        shared = [column for column in rejected.columns if column in key_rejects.columns]
        rejected = pd.concat([rejected, key_rejects[shared]], ignore_index=True, sort=False)

    valid = valid.sort_values(["match_id", "received_at_utc"], kind="stable").reset_index(drop=True)
    rejected = rejected.reset_index(drop=True)
    metrics = {
        "source_rows": int(len(pattern)),
        "source_duplicate_groups": int(
            pattern.loc[
                pattern.duplicated(["match_id", "received_at_utc"], keep=False),
                ["match_id", "received_at_utc"],
            ]
            .drop_duplicates()
            .shape[0]
        ),
        "canonical_rows_before_rejects": int(len(canonical)),
        "canonical_valid_rows": int(len(valid)),
        "canonical_rejected_rows": int(len(rejected)),
        "matches": int(valid["match_id"].nunique()),
        "clock_regressions_segmented": int(valid["clock_regression_sec"].gt(0).sum()),
        "clock_segments": int(valid.groupby(["match_id", "clock_segment_id"]).ngroups),
        "critical_conflict_rows": int(critical_conflicts.sum()),
    }
    return valid, rejected, metrics


def _ambiguous_values(frame: pd.DataFrame, column: str) -> set[str]:
    values = _normal_text(frame[column])
    usable = frame.loc[values.ne("")].copy()
    counts = usable.groupby(column, dropna=False)["match_id"].nunique()
    return {str(value) for value in counts[counts.gt(1)].index}


def _contract_pair_ambiguity(frame: pd.DataFrame) -> set[tuple[str, str]]:
    copy = frame.copy()
    copy["_yes"] = _normal_text(copy["yes_token_id"])
    copy["_no"] = _normal_text(copy["no_token_id"])
    usable = copy.loc[copy["_yes"].ne("") & copy["_no"].ne("")]
    counts = usable.groupby(["_yes", "_no"])["match_id"].nunique()
    return {(str(yes), str(no)) for yes, no in counts[counts.gt(1)].index}


def _settlement_conflict_mask(frame: pd.DataFrame) -> pd.Series:
    copy = frame.copy()
    copy["_settled"] = _safe_bool(copy["settled_win"])
    copy["_radiant"] = _safe_bool(copy["radiant_win"])
    bad_match_token = (
        copy.groupby(["match_id", "token_id"], dropna=False)["_settled"]
        .nunique(dropna=True)
        .loc[lambda values: values.gt(1)]
        .index
    )
    bad_matches = set(
        copy.groupby("match_id", dropna=False)["_radiant"]
        .nunique(dropna=True)
        .loc[lambda values: values.gt(1)]
        .index
    )
    bad_pairs = set(bad_match_token)
    return pd.Series(
        [
            (match_id, token_id) in bad_pairs or match_id in bad_matches
            for match_id, token_id in zip(copy["match_id"], copy["token_id"], strict=True)
        ],
        index=frame.index,
    )


def _append_reason(reason_lists: list[list[str]], mask: pd.Series, reason: str) -> None:
    for offset in np.flatnonzero(mask.fillna(False).to_numpy()):
        reason_lists[int(offset)].append(reason)


def certify_historical_taker(
    clean: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Create a conservative historical top-of-book taker research subset."""

    _require_columns(clean, TAKER_REQUIRED_COLUMNS, "clean executable source")
    source = clean.copy().reset_index(drop=True)
    source["source_row_number"] = np.arange(len(source), dtype=np.int64)
    source["_received_at"] = _utc(source["received_at_utc"])
    source["_book_received_at"] = _utc(source["book_received_at_utc"])

    numeric_columns = (
        "received_at_ns",
        "book_received_at_ns",
        "game_time_sec",
        "book_age_ms",
        "book_best_bid",
        "book_best_ask",
        "book_ask_size",
        "book_spread",
        "source_update_age_sec",
    )
    for column in numeric_columns:
        source[column] = _numeric(source[column])
    source["settled_win"] = _safe_bool(source["settled_win"])
    source["radiant_win"] = _safe_bool(source["radiant_win"])

    reasons: list[list[str]] = [[] for _ in range(len(source))]
    required_values = (
        source["match_id"].notna()
        & _normal_text(source["market_id"]).ne("")
        & _normal_text(source["condition_id"]).ne("")
        & _normal_text(source["token_id"]).ne("")
        & _normal_text(source["yes_token_id"]).ne("")
        & _normal_text(source["no_token_id"]).ne("")
        & source["_received_at"].notna()
        & source["_book_received_at"].notna()
        & source["settled_win"].notna()
        & source["radiant_win"].notna()
    )
    _append_reason(reasons, source["label_market_bucket"].ne("MAP_WINNER"), "not_map_winner")
    _append_reason(reasons, ~required_values, "missing_required_value")

    ambiguous_market = _ambiguous_values(source, "market_id")
    ambiguous_condition = _ambiguous_values(source, "condition_id")
    ambiguous_token = _ambiguous_values(source, "token_id")
    ambiguous_pairs = _contract_pair_ambiguity(source)
    ambiguous = (
        _normal_text(source["market_id"]).isin(ambiguous_market)
        | _normal_text(source["condition_id"]).isin(ambiguous_condition)
        | _normal_text(source["token_id"]).isin(ambiguous_token)
        | pd.Series(
            [
                (str(yes).strip(), str(no).strip()) in ambiguous_pairs
                for yes, no in zip(source["yes_token_id"], source["no_token_id"], strict=True)
            ],
            index=source.index,
        )
    )
    _append_reason(reasons, ambiguous, "ambiguous_contract_mapping")
    _append_reason(reasons, _settlement_conflict_mask(source), "conflicting_settlement")

    duplicate_side = source.duplicated(["match_id", "side", "received_at_ns"], keep=False) | source.duplicated(
        ["match_id", "side", "_received_at"],
        keep=False,
    )
    duplicate_token = source.duplicated(
        ["match_id", "token_id", "received_at_ns"],
        keep=False,
    ) | source.duplicated(["match_id", "token_id", "_received_at"], keep=False)
    _append_reason(reasons, duplicate_side | duplicate_token, "duplicate_event_side_grain")

    future_book = source["book_age_ms"].lt(0) | source["_book_received_at"].gt(source["_received_at"])
    _append_reason(reasons, future_book, "future_book")
    _append_reason(
        reasons,
        source["book_age_ms"].isna() | source["book_age_ms"].gt(TAKER_THRESHOLDS["max_book_age_ms"]),
        "book_too_old",
    )
    valid_book = (
        source["book_best_bid"].gt(0)
        & source["book_best_ask"].lt(1)
        & source["book_best_bid"].lt(source["book_best_ask"])
    )
    _append_reason(reasons, ~valid_book, "invalid_two_sided_book")
    _append_reason(
        reasons,
        source["book_spread"].isna()
        | source["book_spread"].lt(0)
        | source["book_spread"].gt(TAKER_THRESHOLDS["max_spread"]),
        "spread_too_wide",
    )
    _append_reason(
        reasons,
        source["book_ask_size"].isna() | source["book_ask_size"].lt(TAKER_THRESHOLDS["min_ask_size"]),
        "insufficient_ask_depth",
    )
    _append_reason(reasons, source["game_time_sec"].isna() | source["game_time_sec"].lt(0), "negative_game_clock")
    _append_reason(
        reasons,
        source["source_update_age_sec"].isna()
        | source["source_update_age_sec"].lt(0)
        | source["source_update_age_sec"].gt(TAKER_THRESHOLDS["max_source_update_age_sec"]),
        "invalid_source_age",
    )

    source["rejection_reasons"] = ["|".join(row_reasons) for row_reasons in reasons]
    source["primary_rejection_reason"] = [
        next((reason for reason in TAKER_REASON_PRIORITY if reason in row_reasons), "")
        for row_reasons in reasons
    ]

    source = _assign_clock_segments(
        source,
        time_column="_received_at",
        clock_column="game_time_sec",
    )
    source["certified_received_at_utc"] = source["_received_at"]
    source["certified_book_received_at_utc"] = source["_book_received_at"]
    source["certified_received_at_ns"] = source["_received_at"].dt.as_unit("ns").astype("int64")
    source["source_received_at_ns_offset_ms"] = (
        source["received_at_ns"] - source["certified_received_at_ns"]
    ).abs() / 1_000_000.0
    source["timestamp_semantics"] = "parsed_received_at_utc_not_subsecond_arrival"
    source["certification_version"] = CERTIFICATION_VERSION
    source["certification_row_id"] = [
        hashlib.sha256(
            f"{match_id}|{token_id}|{received.isoformat()}".encode("utf-8")
        ).hexdigest()
        for match_id, token_id, received in zip(
            source["match_id"],
            source["token_id"],
            source["_received_at"],
            strict=True,
        )
    ]

    valid = source.loc[source["rejection_reasons"].eq("")].copy()
    rejected = source.loc[source["rejection_reasons"].ne("")].copy()
    internal = ["_received_at", "_book_received_at"]
    valid = valid.drop(columns=internal + ["rejection_reasons", "primary_rejection_reason"])

    reject_columns = [
        "source_row_number",
        "match_id",
        "market_id",
        "condition_id",
        "side",
        "token_id",
        "received_at_utc",
        "received_at_ns",
        "game_time_sec",
        "book_received_at_utc",
        "book_age_ms",
        "rejection_reasons",
        "primary_rejection_reason",
    ]
    rejected = rejected.loc[:, reject_columns].copy()

    valid = valid.sort_values(
        ["match_id", "clock_segment_id", "certified_received_at_utc", "token_id"],
        kind="stable",
    ).reset_index(drop=True)
    rejected = rejected.sort_values("source_row_number", kind="stable").reset_index(drop=True)

    market_columns = [
        column
        for column in (
            "match_id",
            "market_id",
            "condition_id",
            "market_name",
            "market_type",
            "label_market_bucket",
            "current_game_number",
            "series_type",
            "yes_team",
            "no_team",
            "yes_token_id",
            "no_token_id",
            "steam_radiant_team",
            "steam_dire_team",
            "steam_side_mapping",
            "yes_is_radiant",
            "league_id",
        )
        if column in valid.columns
    ]
    markets = valid[market_columns].drop_duplicates().sort_values(["match_id", "market_id"], kind="stable")
    outcomes = (
        valid[["match_id", "radiant_win", "outcome_source"]]
        .drop_duplicates()
        .sort_values("match_id", kind="stable")
    )

    reason_counts = Counter(reason for row_reasons in reasons for reason in row_reasons)
    metrics = {
        "source_rows": int(len(clean)),
        "source_matches": int(clean["match_id"].nunique()),
        "certified_rows": int(len(valid)),
        "certified_matches": int(valid["match_id"].nunique()),
        "rejected_rows": int(len(rejected)),
        "certified_row_rate": float(len(valid) / len(clean)) if len(clean) else 0.0,
        "rejection_reason_counts": dict(sorted(reason_counts.items())),
        "clock_regressions_segmented": int(valid["clock_regression_sec"].gt(0).sum()),
        "clock_segments": int(valid.groupby(["match_id", "clock_segment_id"]).ngroups),
        "leagues": int(valid["league_id"].nunique(dropna=True)) if "league_id" in valid else None,
        "thresholds": TAKER_THRESHOLDS,
    }
    return valid, rejected, markets.reset_index(drop=True), outcomes.reset_index(drop=True), metrics


def _parquet_bytes(frame: pd.DataFrame) -> bytes:
    with tempfile.TemporaryDirectory(prefix="dota2-parquet-write-") as tmp:
        path = Path(tmp) / "table.parquet"
        frame.to_parquet(path, index=False, compression="zstd")
        return path.read_bytes()


def _deterministic_zip(path: Path, members: dict[str, bytes]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for name in sorted(members):
                _validate_member_name(name)
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o100644 << 16
                info.create_system = 3
                archive.writestr(info, members[name], compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _manifest_files(members: dict[str, bytes]) -> dict[str, dict[str, Any]]:
    return {
        name: {
            "bytes": len(payload),
            "sha256": _sha256_bytes(payload),
        }
        for name, payload in sorted(members.items())
    }


def _certified_readme(taker_metrics: dict[str, Any], pattern_metrics: dict[str, Any]) -> bytes:
    text = f"""# Certified Research Dataset v1

This archive is a deterministic, fail-closed derivative of the two embedded
June 23 source archives.

## Valid uses

- `canonical_pattern_snapshots.parquet`: broad state/outcome hypothesis work.
- `certified_historical_taker_snapshots.parquet`: conservative historical
  top-of-book taker diagnostics.
- rejection tables: complete row-level exclusion evidence.

## Prohibited uses

- maker fill or queue simulation;
- subsecond reaction/latency claims;
- strategy promotion or live authorization;
- treating settlement fields as model-time features.

The original `received_at_ns` does not have reliable arrival-clock semantics.
Certified rows use parsed `received_at_utc`, explicitly marked as unsuitable
for subsecond research. Game-clock regressions start a new `clock_segment_id`;
analyses must never cross segments.

Certified taker rows: {taker_metrics['certified_rows']:,} across
{taker_metrics['certified_matches']:,} matches.

Canonical pattern rows: {pattern_metrics['canonical_valid_rows']:,} across
{pattern_metrics['matches']:,} matches.
"""
    return text.encode("utf-8")


def build_certified_archive(
    *,
    root: Path,
    output_path: Path | None = None,
    live_output_path: Path | None = None,
) -> dict[str, Any]:
    """Build the certified research and manifested live archives."""

    root = root.resolve()
    clean_archive = root / CLEAN_ARCHIVE_NAME
    pattern_archive = root / PATTERN_ARCHIVE_NAME
    legacy_live_archive = root / LEGACY_LIVE_ARCHIVE_NAME
    existing_live_archive = root / LIVE_ARCHIVE_NAME
    output_path = (output_path or root / CERTIFIED_ARCHIVE_NAME).resolve()
    live_output_path = (live_output_path or root / LIVE_ARCHIVE_NAME).resolve()

    clean = _read_parquet_member(clean_archive, CLEAN_MEMBER)
    pattern = _read_parquet_member(pattern_archive, PATTERN_MEMBER)
    live_source_path: Path | None = None
    live: pd.DataFrame | None = None
    rebuild_live_archive = False
    if legacy_live_archive.exists():
        live_source_path = legacy_live_archive
        live = _read_parquet_member(legacy_live_archive, LEGACY_LIVE_MEMBER)
        rebuild_live_archive = True
    elif existing_live_archive.exists():
        live_source_path = existing_live_archive
        live = _read_parquet_member(existing_live_archive, LIVE_MEMBER)

    source_audit = audit_source_frames(clean, pattern, live)
    canonical, canonical_rejects, pattern_metrics = canonicalize_pattern_snapshots(pattern)
    taker, taker_rejects, markets, outcomes, taker_metrics = certify_historical_taker(clean)

    data_members = {
        CANONICAL_PATTERN_MEMBER: _parquet_bytes(canonical),
        CANONICAL_PATTERN_REJECT_MEMBER: _parquet_bytes(canonical_rejects),
        CERTIFIED_TAKER_MEMBER: _parquet_bytes(taker),
        TAKER_REJECT_MEMBER: _parquet_bytes(taker_rejects),
        CERTIFIED_MARKETS_MEMBER: _parquet_bytes(markets),
        CERTIFIED_OUTCOMES_MEMBER: _parquet_bytes(outcomes),
        AUDIT_MEMBER: _json_bytes(source_audit),
        README_MEMBER: _certified_readme(taker_metrics, pattern_metrics),
    }
    manifest = {
        "certification_version": CERTIFICATION_VERSION,
        "artifact_kind": "historical_research_only",
        "quality_gate": "passed_after_row_level_exclusions_and_clock_segmentation",
        "source_archives": {
            CLEAN_ARCHIVE_NAME: _sha256_file(clean_archive),
            PATTERN_ARCHIVE_NAME: _sha256_file(pattern_archive),
        },
        "timestamp_semantics": {
            "certified_clock": "parsed received_at_utc",
            "original_received_at_ns_trusted": False,
            "subsecond_use_allowed": False,
        },
        "allowed_uses": [
            "broad state/outcome hypothesis discovery",
            "historical top-of-book taker diagnostics",
            "reproduction of failed-family research",
        ],
        "prohibited_uses": [
            "maker queue or fill simulation",
            "subsecond reaction or latency analysis",
            "confirmatory validation",
            "live strategy authorization",
        ],
        "pattern_metrics": pattern_metrics,
        "taker_metrics": taker_metrics,
        "files": _manifest_files(data_members),
    }
    data_members[MANIFEST_MEMBER] = _json_bytes(manifest)
    _deterministic_zip(output_path, data_members)

    live_result: dict[str, Any] | None = None
    if live is not None and live_source_path is not None and rebuild_live_archive:
        live_data = _parquet_bytes(live)
        live_members = {LIVE_MEMBER: live_data}
        live_manifest = {
            "certification_version": CERTIFICATION_VERSION,
            "artifact_kind": "legacy_live_rest_top_of_book",
            "source_archive": {
                "name": live_source_path.name,
                "sha256": _sha256_file(live_source_path),
            },
            "rows": int(len(live)),
            "matches": int(live["match_id"].nunique()) if "match_id" in live else None,
            "leagues": int(live["league_id"].nunique(dropna=True)) if "league_id" in live else None,
            "maker_grade": False,
            "allowed_uses": ["conservative historical REST top-of-book diagnostics"],
            "prohibited_uses": [
                "maker queue or fill simulation",
                "subsecond latency claims",
                "confirmatory strategy promotion",
            ],
            "limitations": [
                "no full-depth books",
                "no trade-through or cancellation attribution",
                "no connection-segment validity",
                "no boot-scoped monotonic receive clock",
            ],
            "files": _manifest_files(live_members),
        }
        live_members[f"{Path(LIVE_MEMBER).parent}/manifest.json"] = _json_bytes(live_manifest)
        live_members[f"{Path(LIVE_MEMBER).parent}/README.md"] = (
            "# Legacy Live Settled Top-of-Book\n\n"
            "REST/top-of-book research data only. This archive cannot validate maker fills, "
            "queue position, or subsecond latency.\n"
        ).encode("utf-8")
        _deterministic_zip(live_output_path, live_members)
        live_result = {
            "path": str(live_output_path),
            "sha256": _sha256_file(live_output_path),
            "rows": int(len(live)),
            "matches": int(live["match_id"].nunique()) if "match_id" in live else None,
        }
    elif live is not None and live_source_path is not None:
        live_result = {
            "path": str(live_source_path),
            "sha256": _sha256_file(live_source_path),
            "rows": int(len(live)),
            "matches": int(live["match_id"].nunique()) if "match_id" in live else None,
            "reused": True,
        }

    verification = verify_certified_archive(output_path)
    if not verification["passed"]:
        raise ValueError(f"certified archive verification failed: {verification['failures']}")

    return {
        "certification_version": CERTIFICATION_VERSION,
        "certified_archive": {
            "path": str(output_path),
            "sha256": _sha256_file(output_path),
            "bytes": output_path.stat().st_size,
        },
        "live_archive": live_result,
        "source_audit_passed": source_audit["source_passed"],
        "source_critical_failures": source_audit["critical_failures"],
        "pattern_metrics": pattern_metrics,
        "taker_metrics": taker_metrics,
        "verification": verification,
    }


def verify_certified_archive(path: Path) -> dict[str, Any]:
    """Verify hashes, required members, certified grain, and causal constraints."""

    path = path.resolve()
    failures: list[str] = []
    required_members = {
        CANONICAL_PATTERN_MEMBER,
        CERTIFIED_TAKER_MEMBER,
        TAKER_REJECT_MEMBER,
        MANIFEST_MEMBER,
    }
    try:
        with zipfile.ZipFile(path) as archive:
            bad_member = archive.testzip()
            if bad_member is not None:
                failures.append(f"corrupt_member:{bad_member}")
            names = set(archive.namelist())
            missing = required_members - names
            if missing:
                failures.extend(f"missing_member:{name}" for name in sorted(missing))
            if MANIFEST_MEMBER not in names:
                return {"passed": False, "failures": failures, "path": str(path)}
            manifest = json.loads(archive.read(MANIFEST_MEMBER))
            for name, expected in manifest.get("files", {}).items():
                if name not in names:
                    failures.append(f"manifest_member_missing:{name}")
                    continue
                if _sha256_bytes(archive.read(name)) != expected.get("sha256"):
                    failures.append(f"hash_mismatch:{name}")
    except (OSError, zipfile.BadZipFile, json.JSONDecodeError) as exc:
        return {"passed": False, "failures": [f"unreadable_archive:{exc}"], "path": str(path)}

    if not failures:
        taker = _read_parquet_member(path, CERTIFIED_TAKER_MEMBER)
        pattern = _read_parquet_member(path, CANONICAL_PATTERN_MEMBER)
        if taker.duplicated(["match_id", "token_id", "certified_received_at_ns"]).any():
            failures.append("certified_taker_duplicate_token_grain")
        if taker.duplicated(["match_id", "side", "certified_received_at_ns"]).any():
            failures.append("certified_taker_duplicate_event_side_grain")
        if not taker["label_market_bucket"].eq("MAP_WINNER").all():
            failures.append("certified_taker_non_map_winner")
        for column in (
            "match_id",
            "market_id",
            "condition_id",
            "token_id",
            "yes_token_id",
            "no_token_id",
            "settled_win",
            "radiant_win",
            "certified_received_at_utc",
            "certified_book_received_at_utc",
        ):
            if column not in taker.columns or taker[column].isna().any() or _normal_text(taker[column]).eq("").any():
                failures.append(f"certified_taker_missing_required:{column}")
        for column in ("market_id", "condition_id", "token_id"):
            mapping = _ambiguous_identifier_metrics(taker, column)
            if mapping.get("ambiguous_values", 0):
                failures.append(f"certified_taker_ambiguous_mapping:{column}")
        settlement = _settlement_metrics(taker)
        if settlement.get("conflicting_match_token_pairs", 0) or settlement.get("conflicting_matches", 0):
            failures.append("certified_taker_conflicting_settlement")
        future = _utc(taker["certified_book_received_at_utc"]).gt(_utc(taker["certified_received_at_utc"]))
        if future.any() or _numeric(taker["book_age_ms"]).lt(0).any():
            failures.append("certified_taker_future_book")
        valid_book = (
            _numeric(taker["book_best_bid"]).gt(0)
            & _numeric(taker["book_best_ask"]).lt(1)
            & _numeric(taker["book_best_bid"]).lt(_numeric(taker["book_best_ask"]))
        )
        if not valid_book.all():
            failures.append("certified_taker_invalid_two_sided_book")
        if _numeric(taker["book_age_ms"]).gt(TAKER_THRESHOLDS["max_book_age_ms"]).any():
            failures.append("certified_taker_stale_book")
        if (
            _numeric(taker["book_spread"]).lt(0)
            | _numeric(taker["book_spread"]).gt(TAKER_THRESHOLDS["max_spread"])
        ).any():
            failures.append("certified_taker_invalid_spread")
        if _numeric(taker["book_ask_size"]).lt(TAKER_THRESHOLDS["min_ask_size"]).any():
            failures.append("certified_taker_insufficient_ask_depth")
        if _numeric(taker["game_time_sec"]).lt(0).any():
            failures.append("certified_taker_negative_game_clock")
        source_age = _numeric(taker["source_update_age_sec"])
        if (
            source_age.lt(0)
            | source_age.gt(TAKER_THRESHOLDS["max_source_update_age_sec"])
        ).any():
            failures.append("certified_taker_invalid_source_age")
        if taker["certification_row_id"].duplicated().any():
            failures.append("certified_taker_duplicate_row_id")
        if pattern.duplicated(["match_id", "received_at_utc"]).any():
            failures.append("canonical_pattern_duplicate_grain")
        if pattern["canonical_row_id"].duplicated().any():
            failures.append("canonical_pattern_duplicate_row_id")
        if pattern[list(PATTERN_CRITICAL_FIELDS)].isna().any().any():
            failures.append("canonical_pattern_missing_critical_state")
        for label, frame in (("taker", taker), ("pattern", pattern)):
            ordered = frame.sort_values(["match_id", "clock_segment_id", "received_at_utc"], kind="stable")
            delta = ordered.groupby(["match_id", "clock_segment_id"], sort=False)["game_time_sec"].diff()
            if _numeric(delta).lt(0).any():
                failures.append(f"{label}_clock_regression_within_segment")

    return {
        "passed": not failures,
        "failures": failures,
        "path": str(path),
        "sha256": _sha256_file(path) if path.exists() else None,
    }


def audit_embedded_archives(root: Path) -> dict[str, Any]:
    root = root.resolve()
    clean = _read_parquet_member(root / CLEAN_ARCHIVE_NAME, CLEAN_MEMBER)
    pattern = _read_parquet_member(root / PATTERN_ARCHIVE_NAME, PATTERN_MEMBER)
    live: pd.DataFrame | None = None
    if (root / LEGACY_LIVE_ARCHIVE_NAME).exists():
        live = _read_parquet_member(root / LEGACY_LIVE_ARCHIVE_NAME, LEGACY_LIVE_MEMBER)
    elif (root / LIVE_ARCHIVE_NAME).exists():
        live = _read_parquet_member(root / LIVE_ARCHIVE_NAME, LIVE_MEMBER)
    return audit_source_frames(clean, pattern, live)


def add_dataset_audit_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--no-fail", action="store_true", help="emit findings without a non-zero exit status")


def add_dataset_certification_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--live-output", type=Path, default=None)


def add_dataset_verification_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--archive", type=Path, default=Path(CERTIFIED_ARCHIVE_NAME))
