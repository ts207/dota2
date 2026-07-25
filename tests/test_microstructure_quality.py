from __future__ import annotations

import math

import pandas as pd

from dota2bot.microstructure_quality import build_microstructure_quality_report


def test_quality_report_duration_weights_invalid_segments_and_metadata():
    books = pd.DataFrame(
        [
            _book(0, True, "ok"),
            _book(100_000_000, True, "ok"),
            _book(200_000_000, False, "rest_hash_mismatch"),
            _book(300_000_000, True, "ok"),
        ]
    )
    events = pd.DataFrame(
        [
            {
                "asset_id": "token",
                "event_type": "book",
                "received_monotonic_ns": 0,
                "clock_boot_id": "boot",
            },
            {
                "asset_id": "token",
                "event_type": "price_change",
                "received_monotonic_ns": 100_000_000,
                "clock_boot_id": "boot",
            },
        ]
    )
    games = pd.DataFrame(
        [
            {
                "match_id": "match",
                "received_monotonic_ns": 0,
                "clock_boot_id": "boot",
            },
            {
                "match_id": "match",
                "received_monotonic_ns": 5_000_000_000,
                "clock_boot_id": "boot",
            },
        ]
    )
    metadata = pd.DataFrame([{"token_id": "token"}])

    report = build_microstructure_quality_report(
        books,
        events,
        games,
        metadata,
    )

    assert report["analysis_ready"] is False
    assert report["valid_book_state_fraction"] == 0.75
    assert math.isclose(report["valid_duration_fraction"], 2 / 3)
    assert report["metadata_coverage"] == 1.0
    assert report["invalid_reasons"] == {"rest_hash_mismatch": 1}
    assert report["event_counts"] == {"book": 1, "price_change": 1}
    assert report["gc_cadence_ms"]["median"] == 5000
    assert report["tokens"][0]["invalid_reasons"] == {
        "rest_hash_mismatch": 1
    }


def test_quality_report_is_ready_only_when_clock_metadata_and_duration_pass():
    books = pd.DataFrame(
        [
            _book(0, True, "ok"),
            _book(100_000_000, True, "ok"),
        ]
    )
    events = pd.DataFrame(
        [
            {
                "asset_id": "token",
                "event_type": "book",
                "received_monotonic_ns": 0,
                "clock_boot_id": "boot",
            }
        ]
    )
    games = pd.DataFrame(
        [
            {
                "match_id": "match",
                "received_monotonic_ns": 0,
                "clock_boot_id": "boot",
            }
        ]
    )

    ready = build_microstructure_quality_report(
        books,
        events,
        games,
        pd.DataFrame([{"token_id": "token"}]),
    )
    missing_metadata = build_microstructure_quality_report(
        books,
        events,
        games,
        pd.DataFrame([{"token_id": "other"}]),
    )

    assert ready["analysis_ready"] is True
    assert missing_metadata["analysis_ready"] is False


def _book(observed_ns: int, valid: bool, reason: str) -> dict:
    return {
        "asset_id": "token",
        "received_monotonic_ns": observed_ns,
        "clock_boot_id": "boot",
        "is_valid": valid,
        "quality_reason": reason,
        "source_event_type": "book",
    }
