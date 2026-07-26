from __future__ import annotations

import math

import pandas as pd

from dota2bot.microstructure_reaction import (
    build_reaction_curve,
    detect_gc_state_events,
    summarize_reaction_curve,
)


def test_detect_gc_events_uses_first_local_monotonic_observation():
    snapshots = pd.DataFrame(
        [
            {
                "match_id": "m1",
                "current_game_number": 1,
                "market_id": "market",
                "token_id": "yes",
                "side": "YES",
                "league_id": "league",
                "received_at_ns": 100,
                "received_monotonic_ns": 1_000_000_000,
                "clock_boot_id": "boot",
                "game_time_sec": 600,
                "side_is_radiant": True,
                "radiant_score": 10,
                "dire_score": 8,
                "radiant_lead": 500,
                "book_best_ask": 0.51,
            },
            {
                "match_id": "m1",
                "current_game_number": 1,
                "market_id": "market",
                "token_id": "yes",
                "side": "YES",
                "league_id": "league",
                "received_at_ns": 200,
                "received_monotonic_ns": 2_000_000_000,
                "clock_boot_id": "boot",
                "game_time_sec": 601,
                "side_is_radiant": True,
                "radiant_score": 11,
                "dire_score": 8,
                "radiant_lead": 1800,
                "book_best_ask": 0.52,
            },
        ]
    )

    events = detect_gc_state_events(snapshots, min_networth_jump=1000)

    assert events["event_type"].tolist() == ["state_bundle"]
    assert events["direction"].tolist() == [1]
    assert events["magnitude"].tolist() == [1300.0]
    assert events["event_monotonic_ns"].tolist() == [2_000_000_000]
    assert "radiant_kills" in events.iloc[0]["components_json"]
    assert "radiant_networth_change" in events.iloc[0]["components_json"]
    assert events["event_time_basis"].unique().tolist() == [
        "first_local_gc_detection"
    ]


def test_reaction_curve_uses_last_known_state_and_invalidations_fail_closed():
    events = pd.DataFrame(
        [
            {
                "event_id": "event",
                "canonical_event_id": "canonical",
                "match_id": "m1",
                "token_id": "yes",
                "event_type": "kill_for",
                "direction": 1,
                "event_monotonic_ns": 2_000_000_000,
                "clock_boot_id": "boot",
            }
        ]
    )
    books = pd.DataFrame(
        [
            _book(1_900_000_000, bid=0.49, ask=0.51, valid=True),
            _book(2_100_000_000, bid=0.51, ask=0.53, valid=True),
            _book(
                2_200_000_000,
                bid=0.51,
                ask=0.53,
                valid=False,
                reason="rest_hash_mismatch",
            ),
        ]
    )
    trades = pd.DataFrame(
        [
            {
                "asset_id": "yes",
                "received_monotonic_ns": 2_050_000_000,
                "clock_boot_id": "boot",
                "event_type": "last_trade_price",
                "side": "SELL",
                "size": 7,
            }
        ]
    )

    curve = build_reaction_curve(
        events,
        books,
        trades,
        horizons_ms=[100, 250],
        max_state_age_ms=500,
    )

    first = curve[curve["horizon_ms"].eq(100)].iloc[0]
    assert bool(first["reaction_valid"]) is True
    assert first["baseline_mid"] == 0.50
    assert first["observed_mid"] == 0.52
    assert math.isclose(first["directional_mid_change"], 0.02)
    assert first["first_reprice_ms"] == 100.0
    assert first["sell_trade_volume"] == 7.0

    second = curve[curve["horizon_ms"].eq(250)].iloc[0]
    assert bool(second["reaction_valid"]) is False
    assert second["reaction_quality_reason"] == (
        "invalid_horizon:rest_hash_mismatch"
    )

    summary = summarize_reaction_curve(curve)
    assert summary["valid_curve_rows"] == 1
    assert summary["invalid_curve_rows"] == 1
    assert summary["groups"][0]["independent_matches"] == 1


def test_different_monotonic_clock_epoch_cannot_be_joined():
    events = pd.DataFrame(
        [
            {
                "event_id": "event",
                "canonical_event_id": "canonical",
                "match_id": "m1",
                "token_id": "yes",
                "event_type": "kill_for",
                "direction": 1,
                "event_monotonic_ns": 2_000_000_000,
                "clock_boot_id": "boot-a",
            }
        ]
    )
    books = pd.DataFrame(
        [
            {
                **_book(1_900_000_000, bid=0.49, ask=0.51, valid=True),
                "clock_boot_id": "boot-b",
            }
        ]
    )

    curve = build_reaction_curve(events, books, horizons_ms=[100])

    assert bool(curve.iloc[0]["reaction_valid"]) is False
    assert curve.iloc[0]["reaction_quality_reason"] == "missing_baseline_book"


def _book(
    monotonic_ns: int,
    *,
    bid: float,
    ask: float,
    valid: bool,
    reason: str = "ok",
) -> dict:
    return {
        "asset_id": "yes",
        "received_monotonic_ns": monotonic_ns,
        "clock_boot_id": "boot",
        "segment_id": "segment",
        "is_valid": valid,
        "quality_reason": reason,
        "best_bid": bid,
        "best_ask": ask,
        "best_bid_size": 10,
        "best_ask_size": 12,
    }
