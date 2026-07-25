from __future__ import annotations

import json

from dota2bot.book_reconstruction import OrderBookReconstructor


def _event(
    event_type: str,
    *,
    event_id: str,
    monotonic_ns: int,
    book_hash: str | None = None,
    best_bid: float | None = None,
    best_ask: float | None = None,
) -> dict:
    return {
        "event_id": event_id,
        "connection_id": "connection",
        "event_type": event_type,
        "market_id": "condition",
        "asset_id": "token",
        "received_at_ns": 1_800_000_000_000_000_000 + monotonic_ns,
        "received_monotonic_ns": monotonic_ns,
        "clock_boot_id": "boot",
        "exchange_timestamp_ns": None,
        "book_hash": book_hash,
        "best_bid": best_bid,
        "best_ask": best_ask,
    }


def _level(event_id: str, side: str, price: float, size: float) -> dict:
    return {
        "event_id": event_id,
        "side": side,
        "price": price,
        "size": size,
    }


def test_snapshot_and_absolute_changes_reconstruct_full_depth():
    reconstructor = OrderBookReconstructor()
    snapshot = reconstructor.apply(
        _event(
            "book",
            event_id="snapshot",
            monotonic_ns=100,
            book_hash="h1",
            best_bid=0.49,
            best_ask=0.51,
        ),
        [
            _level("snapshot", "BID", 0.49, 10),
            _level("snapshot", "BID", 0.48, 20),
            _level("snapshot", "ASK", 0.51, 30),
            _level("snapshot", "ASK", 0.52, 40),
        ],
    )
    assert snapshot is not None
    assert snapshot["is_valid"] is True
    segment_id = snapshot["segment_id"]

    changed = reconstructor.apply(
        _event(
            "price_change",
            event_id="change",
            monotonic_ns=200,
            book_hash="h2",
            best_bid=0.48,
            best_ask=0.51,
        ),
        [_level("change", "BID", 0.49, 0)],
    )

    assert changed is not None
    assert changed["is_valid"] is True
    assert changed["segment_id"] == segment_id
    assert json.loads(changed["bids_json"]) == [{"price": 0.48, "size": 20.0}]
    assert changed["best_bid"] == 0.48
    assert changed["best_ask"] == 0.51


def test_delta_before_snapshot_fails_closed_until_new_snapshot():
    reconstructor = OrderBookReconstructor()
    invalid = reconstructor.apply(
        _event(
            "price_change",
            event_id="change",
            monotonic_ns=100,
            book_hash="h1",
            best_bid=0.49,
            best_ask=0.51,
        ),
        [_level("change", "BID", 0.49, 10)],
    )

    assert invalid is not None
    assert invalid["is_valid"] is False
    assert invalid["quality_reason"] == "awaiting_ws_snapshot"
    assert invalid["segment_id"] is None

    recovered = reconstructor.apply(
        _event(
            "book",
            event_id="snapshot",
            monotonic_ns=200,
            book_hash="h2",
            best_bid=0.49,
            best_ask=0.51,
        ),
        [
            _level("snapshot", "BID", 0.49, 10),
            _level("snapshot", "ASK", 0.51, 10),
        ],
    )
    assert recovered is not None
    assert recovered["is_valid"] is True


def test_rest_hash_mismatch_invalidates_segment_until_new_ws_snapshot():
    reconstructor = OrderBookReconstructor()
    first = reconstructor.apply(
        _event(
            "book",
            event_id="snapshot",
            monotonic_ns=100,
            book_hash="ws-hash",
            best_bid=0.49,
            best_ask=0.51,
        ),
        [
            _level("snapshot", "BID", 0.49, 10),
            _level("snapshot", "ASK", 0.51, 10),
        ],
    )
    assert first is not None

    mismatch = reconstructor.apply(
        _event(
            "rest_reconciliation_book",
            event_id="rest",
            monotonic_ns=200,
            book_hash="rest-hash",
            best_bid=0.49,
            best_ask=0.51,
        )
    )

    assert mismatch is not None
    assert mismatch["is_valid"] is False
    assert mismatch["quality_reason"] == "rest_hash_mismatch"
    assert mismatch["segment_id"] == first["segment_id"]

    still_invalid = reconstructor.apply(
        _event(
            "price_change",
            event_id="change",
            monotonic_ns=300,
            book_hash="next-hash",
            best_bid=0.49,
            best_ask=0.51,
        ),
        [_level("change", "BID", 0.49, 8)],
    )
    assert still_invalid is not None
    assert still_invalid["is_valid"] is False
    assert still_invalid["quality_reason"] == "awaiting_ws_snapshot"


def test_crossed_book_and_connection_gap_are_never_research_valid():
    reconstructor = OrderBookReconstructor()
    crossed = reconstructor.apply(
        _event(
            "book",
            event_id="snapshot",
            monotonic_ns=100,
            book_hash="h1",
            best_bid=0.51,
            best_ask=0.50,
        ),
        [
            _level("snapshot", "BID", 0.51, 10),
            _level("snapshot", "ASK", 0.50, 10),
        ],
    )
    assert crossed is not None
    assert crossed["is_valid"] is False
    assert crossed["quality_reason"] == "crossed_or_locked_book"

    invalidations = reconstructor.invalidate(
        asset_ids=["token"],
        reason="connection_gap",
        connection_id="connection",
        received_at_ns=1_800_000_000_000_000_500,
        received_monotonic_ns=500,
        clock_boot_id="boot",
    )
    assert len(invalidations) == 1
    assert invalidations[0]["is_valid"] is False
    assert invalidations[0]["quality_reason"] == "connection_gap"


def test_boundary_best_quote_sentinel_preserves_one_sided_valid_book():
    reconstructor = OrderBookReconstructor()

    state = reconstructor.apply(
        _event(
            "book",
            event_id="snapshot",
            monotonic_ns=100,
            book_hash="h1",
            best_bid=0.49,
            best_ask=1.0,
        ),
        [_level("snapshot", "BID", 0.49, 10)],
    )

    assert state is not None
    assert state["is_valid"] is True
    assert state["best_bid"] == 0.49
    assert state["best_ask"] is None
