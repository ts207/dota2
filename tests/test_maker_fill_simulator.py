from __future__ import annotations

import json
import math

import pandas as pd

from dota2bot.execution_costs import MarketExecutionParameters
from dota2bot.maker_fill_simulator import (
    MakerOrder,
    simulate_maker_order,
    simulate_maker_orders,
)


def _parameters() -> MarketExecutionParameters:
    return MarketExecutionParameters(
        condition_id="condition",
        minimum_tick_size=0.01,
        minimum_order_size=5,
        fee_rate=0.05,
    )


def _order(**overrides) -> MakerOrder:
    values = {
        "asset_id": "token",
        "side": "BUY",
        "price": 0.50,
        "size": 5,
        "submitted_monotonic_ns": 1_000_000_000,
        "clock_boot_id": "boot",
        "submit_latency_ms": 100,
        "max_rest_ms": 2000,
    }
    values.update(overrides)
    return MakerOrder(**values)


def _book(
    observed_ns: int,
    *,
    bid_depth: float,
    valid: bool = True,
    reason: str = "ok",
    segment: str = "segment",
    best_bid: float = 0.50,
    best_ask: float = 0.52,
) -> dict:
    bids = [] if bid_depth == 0 else [{"price": 0.50, "size": bid_depth}]
    return {
        "asset_id": "token",
        "clock_boot_id": "boot",
        "received_monotonic_ns": observed_ns,
        "segment_id": segment,
        "is_valid": valid,
        "quality_reason": reason,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "bids_json": json.dumps(bids),
        "asks_json": json.dumps([{"price": best_ask, "size": 20}]),
    }


def _trade(observed_ns: int, size: float, *, side: str = "SELL") -> dict:
    return {
        "asset_id": "token",
        "clock_boot_id": "boot",
        "received_monotonic_ns": observed_ns,
        "event_type": "last_trade_price",
        "side": side,
        "price": 0.50,
        "size": size,
    }


def _by_scenario(results: list[dict]) -> dict[str, dict]:
    return {row["scenario"]: row for row in results}


def test_base_allows_partial_fill_but_pessimistic_requires_full_trade_through():
    books = pd.DataFrame(
        [
            _book(900_000_000, bid_depth=10),
            _book(1_100_000_000, bid_depth=10),
        ]
    )
    # Public ``side`` semantics are not assumed. A trade at our bid is
    # sufficient evidence that bid liquidity traded through.
    trades = pd.DataFrame([_trade(1_500_000_000, 12, side="BUY")])

    results = _by_scenario(
        simulate_maker_order(
            _order(),
            books,
            trades,
            parameters=_parameters(),
        )
    )

    assert results["pessimistic"]["status"] == "no_fill"
    assert results["pessimistic"]["filled_size"] == 0
    assert results["base"]["status"] == "partial_fill"
    assert results["base"]["filled_size"] == 2
    assert results["base"]["initial_queue_ahead"] == 10
    assert results["base"]["maker_fee_usdc"] == 0


def test_pessimistic_fills_only_after_queue_and_complete_order_trade_through():
    books = pd.DataFrame(
        [
            _book(900_000_000, bid_depth=10),
            _book(1_100_000_000, bid_depth=10),
        ]
    )
    trades = pd.DataFrame([_trade(1_500_000_000, 15)])

    results = _by_scenario(
        simulate_maker_order(
            _order(),
            books,
            trades,
            parameters=_parameters(),
        )
    )

    assert results["pessimistic"]["status"] == "full_fill"
    assert results["pessimistic"]["filled_size"] == 5
    assert results["pessimistic"]["full_fill_monotonic_ns"] == 1_500_000_000


def test_optimistic_cancellation_credit_is_bounded_and_applied_before_trade():
    books = pd.DataFrame(
        [
            _book(900_000_000, bid_depth=10),
            _book(1_100_000_000, bid_depth=10),
            _book(1_300_000_000, bid_depth=5),
        ]
    )
    trades = pd.DataFrame([_trade(1_500_000_000, 8)])

    results = _by_scenario(
        simulate_maker_order(
            _order(),
            books,
            trades,
            parameters=_parameters(),
            optimistic_cancellation_fraction=0.50,
        )
    )

    assert results["base"]["status"] == "no_fill"
    assert results["optimistic"]["status"] == "partial_fill"
    assert results["optimistic"]["filled_size"] == 3
    assert results["optimistic"]["cancellation_credit"] == 5


def test_invalid_segment_stops_fill_simulation_before_later_trade():
    books = pd.DataFrame(
        [
            _book(900_000_000, bid_depth=10),
            _book(1_100_000_000, bid_depth=10),
            _book(
                1_300_000_000,
                bid_depth=10,
                valid=False,
                reason="rest_hash_mismatch",
            ),
        ]
    )
    trades = pd.DataFrame([_trade(1_500_000_000, 20)])

    results = _by_scenario(
        simulate_maker_order(
            _order(),
            books,
            trades,
            parameters=_parameters(),
        )
    )

    assert all(row["status"] == "no_fill" for row in results.values())
    assert all(
        row["termination_reason"] == "invalid_segment:rest_hash_mismatch"
        for row in results.values()
    )


def test_post_only_cross_and_clock_epoch_mismatch_reject_order():
    crossing_books = pd.DataFrame(
        [
            _book(
                900_000_000,
                bid_depth=10,
                best_bid=0.48,
                best_ask=0.50,
            ),
            _book(
                1_100_000_000,
                bid_depth=10,
                best_bid=0.48,
                best_ask=0.50,
            ),
        ]
    )
    empty_trades = pd.DataFrame(
        columns=[
            "asset_id",
            "clock_boot_id",
            "received_monotonic_ns",
            "event_type",
            "side",
            "price",
            "size",
        ]
    )

    crossing = simulate_maker_order(
        _order(),
        crossing_books,
        empty_trades,
        parameters=_parameters(),
    )
    assert all(row["status"] == "rejected" for row in crossing)
    assert all(
        row["termination_reason"] == "post_only_would_cross" for row in crossing
    )

    wrong_clock = crossing_books.copy()
    wrong_clock["clock_boot_id"] = "another-boot"
    mismatch = simulate_maker_order(
        _order(price=0.49),
        wrong_clock,
        empty_trades,
        parameters=_parameters(),
    )
    assert all(
        row["termination_reason"] == "missing_submission_book" for row in mismatch
    )


def test_fill_markout_uses_same_valid_segment():
    books = pd.DataFrame(
        [
            _book(900_000_000, bid_depth=0, best_bid=0.49),
            _book(1_100_000_000, bid_depth=0, best_bid=0.49),
            _book(2_500_000_000, bid_depth=0, best_bid=0.53, best_ask=0.55),
        ]
    )
    trades = pd.DataFrame([_trade(1_500_000_000, 5)])

    result = _by_scenario(
        simulate_maker_order(
            _order(price=0.50),
            books,
            trades,
            parameters=_parameters(),
            markout_horizons_ms=[1000],
        )
    )["base"]

    assert result["status"] == "full_fill"
    assert math.isclose(result["markout_1000ms"], 0.04)
    assert math.isclose(result["liquidation_markout_1000ms"], 0.03)
    assert result["markout_state_age_ms_1000ms"] == 0


def test_batch_simulation_uses_metadata_known_at_order_time():
    books = pd.DataFrame(
        [
            _book(900_000_000, bid_depth=0, best_bid=0.49),
            _book(1_100_000_000, bid_depth=0, best_bid=0.49),
        ]
    )
    trades = pd.DataFrame([_trade(1_500_000_000, 5)])
    orders = pd.DataFrame(
        [
            {
                "order_id": "order",
                "asset_id": "token",
                "side": "BUY",
                "price": 0.50,
                "size": 5,
                "submitted_monotonic_ns": 1_000_000_000,
                "clock_boot_id": "boot",
                "strategy_name": "stable_state_discount_maker_v1",
                "maker_contract_hash": "a" * 64,
                "fair_model_hash": "b" * 64,
                "settlement_equivalence_id": "equivalent",
                "settlement_rule_hash": "c" * 64,
                "match_id": "match",
                "league_id": "league",
                "settled_win": True,
            }
        ]
    )
    metadata = pd.DataFrame(
        [
            {
                "metadata_event_id": "past",
                "token_id": "token",
                "condition_id": "condition",
                "minimum_tick_size": 0.01,
                "minimum_order_size": 5,
                "received_monotonic_ns": 500_000_000,
                "clock_boot_id": "boot",
            },
            {
                "metadata_event_id": "future",
                "token_id": "token",
                "condition_id": "condition",
                "minimum_tick_size": 0.10,
                "minimum_order_size": 50,
                "received_monotonic_ns": 2_000_000_000,
                "clock_boot_id": "boot",
            },
        ]
    )

    results = simulate_maker_orders(orders, books, trades, metadata)

    assert set(results["metadata_event_id"]) == {"past"}
    assert set(results["strategy_name"]) == {
        "stable_state_discount_maker_v1"
    }
