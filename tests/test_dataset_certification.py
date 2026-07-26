from __future__ import annotations

import zipfile
from pathlib import Path

import pandas as pd

from dota2bot.dataset_certification import (
    CLEAN_ARCHIVE_NAME,
    CLEAN_MEMBER,
    LEGACY_LIVE_ARCHIVE_NAME,
    LEGACY_LIVE_MEMBER,
    PATTERN_ARCHIVE_NAME,
    PATTERN_MEMBER,
    audit_source_frames,
    build_certified_archive,
    canonicalize_pattern_snapshots,
    certify_historical_taker,
    verify_certified_archive,
)


def _pattern_frame() -> pd.DataFrame:
    rows = [
        {
            "match_id": 1,
            "received_at_utc": "2026-01-01T00:00:00Z",
            "received_at_ns": 1_767_225_600_000_000_000,
            "game_time_sec": 10,
            "radiant_lead": 100,
            "radiant_score": 1,
            "dire_score": 0,
            "radiant_win": True,
            "league_id": None,
            "radiant_net_worth": None,
            "dire_net_worth": None,
            "net_worth_diff": 100,
            "source_file": "logs/raw_snapshots.csv",
        },
        {
            "match_id": 1,
            "received_at_utc": "2026-01-01T00:00:00Z",
            "received_at_ns": 1_767_225_600_123_000_000,
            "game_time_sec": 10,
            "radiant_lead": None,
            "radiant_score": 1,
            "dire_score": 0,
            "radiant_win": True,
            "league_id": 99,
            "radiant_net_worth": 1_100,
            "dire_net_worth": 1_000,
            "net_worth_diff": 100,
            "source_file": "rich_context.csv",
        },
        {
            "match_id": 1,
            "received_at_utc": "2026-01-01T00:00:01Z",
            "received_at_ns": 1_767_225_601_000_000_000,
            "game_time_sec": 5,
            "radiant_lead": 50,
            "radiant_score": 1,
            "dire_score": 0,
            "radiant_win": True,
            "league_id": 99,
            "radiant_net_worth": 1_050,
            "dire_net_worth": 1_000,
            "net_worth_diff": 50,
            "source_file": "backfill",
        },
        {
            "match_id": 2,
            "received_at_utc": "2026-01-01T00:00:02Z",
            "received_at_ns": 1_767_225_602_000_000_000,
            "game_time_sec": None,
            "radiant_lead": 0,
            "radiant_score": 0,
            "dire_score": 0,
            "radiant_win": False,
            "league_id": 99,
            "radiant_net_worth": 1_000,
            "dire_net_worth": 1_000,
            "net_worth_diff": 0,
            "source_file": "backfill",
        },
    ]
    return pd.DataFrame(rows)


def _clean_row(
    *,
    match_id: int,
    side: str,
    token_id: str,
    yes_token_id: str,
    no_token_id: str,
    received_at: str,
    received_at_ns: int,
    game_time_sec: float = 10,
    book_received_at: str | None = None,
    book_age_ms: float = 100,
    label: str = "MAP_WINNER",
    settled_win: bool = True,
    market_id: str | None = None,
    condition_id: str | None = None,
) -> dict[str, object]:
    market_id = market_id or f"market-{match_id}"
    condition_id = condition_id or f"condition-{match_id}"
    return {
        "match_id": match_id,
        "market_id": market_id,
        "condition_id": condition_id,
        "market_name": f"Map {match_id}",
        "market_type": "MAP_WINNER",
        "label_market_bucket": label,
        "current_game_number": 1,
        "series_type": "bo3",
        "side": side,
        "token_id": token_id,
        "yes_token_id": yes_token_id,
        "no_token_id": no_token_id,
        "received_at_utc": received_at,
        "received_at_ns": received_at_ns,
        "game_time_sec": game_time_sec,
        "book_received_at_utc": book_received_at or received_at,
        "book_received_at_ns": received_at_ns,
        "book_age_ms": book_age_ms,
        "book_best_bid": 0.45,
        "book_best_ask": 0.47,
        "book_ask_size": 150,
        "book_spread": 0.02,
        "settled_win": settled_win,
        "radiant_win": True,
        "source_update_age_sec": 1,
        "outcome_source": "fixture",
        "yes_team": "Radiant",
        "no_team": "Dire",
        "steam_radiant_team": "Radiant",
        "steam_dire_team": "Dire",
        "steam_side_mapping": "exact",
        "yes_is_radiant": True,
        "league_id": 99,
    }


def _clean_frame() -> pd.DataFrame:
    rows = [
        _clean_row(
            match_id=1,
            side="YES",
            token_id="yes-1",
            yes_token_id="yes-1",
            no_token_id="no-1",
            received_at="2026-01-01T00:00:00Z",
            received_at_ns=1_767_225_600_000_000_000,
            settled_win=True,
        ),
        _clean_row(
            match_id=1,
            side="NO",
            token_id="no-1",
            yes_token_id="yes-1",
            no_token_id="no-1",
            received_at="2026-01-01T00:00:00Z",
            received_at_ns=1_767_225_600_000_000_000,
            settled_win=False,
        ),
        _clean_row(
            match_id=1,
            side="YES",
            token_id="yes-1",
            yes_token_id="yes-1",
            no_token_id="no-1",
            received_at="2026-01-01T00:00:01Z",
            received_at_ns=1_767_225_601_000_000_000,
            game_time_sec=5,
            settled_win=True,
        ),
        _clean_row(
            match_id=3,
            side="YES",
            token_id="yes-3",
            yes_token_id="yes-3",
            no_token_id="no-3",
            received_at="2026-01-01T00:00:02Z",
            received_at_ns=1_767_225_602_000_000_000,
            book_age_ms=9_000,
        ),
        _clean_row(
            match_id=4,
            side="YES",
            token_id="yes-4",
            yes_token_id="yes-4",
            no_token_id="no-4",
            received_at="2026-01-01T00:00:03Z",
            received_at_ns=1_767_225_603_000_000_000,
            book_received_at="2026-01-01T00:00:04Z",
            book_age_ms=-1_000,
        ),
        _clean_row(
            match_id=5,
            side="YES",
            token_id="ambiguous",
            yes_token_id="ambiguous",
            no_token_id="no-5",
            received_at="2026-01-01T00:00:05Z",
            received_at_ns=1_767_225_605_000_000_000,
        ),
        _clean_row(
            match_id=6,
            side="YES",
            token_id="ambiguous",
            yes_token_id="ambiguous",
            no_token_id="no-6",
            received_at="2026-01-01T00:00:06Z",
            received_at_ns=1_767_225_606_000_000_000,
        ),
    ]
    return pd.DataFrame(rows)


def _write_archive(path: Path, member: str, frame: pd.DataFrame) -> None:
    parquet_path = path.with_suffix(".parquet")
    frame.to_parquet(parquet_path, index=False)
    try:
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(parquet_path, member)
    finally:
        parquet_path.unlink()


def test_canonical_pattern_coalesces_complementary_rows_and_segments_clock() -> None:
    canonical, rejects, metrics = canonicalize_pattern_snapshots(_pattern_frame())

    assert len(canonical) == 2
    assert len(rejects) == 1
    assert metrics["source_duplicate_groups"] == 1
    assert metrics["clock_regressions_segmented"] == 1
    first = canonical.iloc[0]
    assert first["radiant_lead"] == 100
    assert first["radiant_net_worth"] == 1_100
    assert first["league_id"] == 99
    assert first["canonical_source_row_count"] == 2
    assert first["canonical_conflict_fields"] == ""
    assert canonical["clock_segment_id"].tolist() == [0, 1]


def test_taker_certification_is_fail_closed_and_preserves_reject_reasons() -> None:
    clean = _clean_frame()
    certified, rejects, markets, outcomes, metrics = certify_historical_taker(clean)

    assert len(certified) == 3
    assert certified["match_id"].eq(1).all()
    assert certified["clock_segment_id"].tolist() == [0, 0, 1]
    assert not certified.duplicated(["match_id", "token_id", "received_at_ns"]).any()
    assert metrics["clock_regressions_segmented"] == 1
    assert metrics["rejection_reason_counts"]["book_too_old"] == 1
    assert metrics["rejection_reason_counts"]["future_book"] == 1
    assert metrics["rejection_reason_counts"]["ambiguous_contract_mapping"] == 2
    assert set(rejects["match_id"]) == {3, 4, 5, 6}
    assert len(markets) == 1
    assert len(outcomes) == 1


def test_source_audit_flags_dirty_inputs() -> None:
    pattern = _pattern_frame()
    clean = _clean_frame()

    result = audit_source_frames(clean, pattern)

    assert not result["source_passed"]
    assert "pattern_duplicate_state_grain" in result["critical_failures"]
    assert "pattern_game_clock_regression" in result["critical_failures"]
    assert "clean_token_id_mapping_ambiguous" in result["critical_failures"]
    assert result["pattern"]["checks"]["duplicate_conflicts"]["total_critical_conflict_groups"] == 0


def test_archive_build_is_deterministic_and_verifiable(tmp_path: Path) -> None:
    clean = _clean_frame()
    pattern = _pattern_frame()
    _write_archive(tmp_path / CLEAN_ARCHIVE_NAME, CLEAN_MEMBER, clean)
    _write_archive(tmp_path / PATTERN_ARCHIVE_NAME, PATTERN_MEMBER, pattern)
    _write_archive(tmp_path / LEGACY_LIVE_ARCHIVE_NAME, LEGACY_LIVE_MEMBER, clean)

    first = tmp_path / "first-certified.zip"
    second = tmp_path / "second-certified.zip"
    first_live = tmp_path / "first-live.zip"
    second_live = tmp_path / "second-live.zip"
    first_result = build_certified_archive(
        root=tmp_path,
        output_path=first,
        live_output_path=first_live,
    )
    second_result = build_certified_archive(
        root=tmp_path,
        output_path=second,
        live_output_path=second_live,
    )

    assert first.read_bytes() == second.read_bytes()
    assert first_live.read_bytes() == second_live.read_bytes()
    assert first_result["certified_archive"]["sha256"] == second_result["certified_archive"]["sha256"]
    assert verify_certified_archive(first)["passed"]
