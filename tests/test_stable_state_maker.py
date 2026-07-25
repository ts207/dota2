from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import pandas as pd

from dota2bot.stable_state_maker import (
    StableStateMakerConfig,
    generate_stable_state_maker_orders,
)


def test_stable_state_candidate_uses_lower_bound_asof_state_and_metadata():
    score_time = 10_000_000_000
    scores = pd.DataFrame(
        [
            {
                "match_id": "m1",
                "current_game_number": 1,
                "league_id": "league",
                "token_id": "yes",
                "clock_boot_id": "boot",
                "received_monotonic_ns": score_time,
                "fair_prob": 0.64,
                "fair_prob_se": 0.02,
                "fair_model_hash": "f" * 64,
                "settlement_equivalence_id": "m1-map1-yes",
                "settlement_rule_hash": "e" * 64,
                "settled_win": True,
            }
        ]
    )
    books = pd.DataFrame(
        [
            {
                "asset_id": "yes",
                "clock_boot_id": "boot",
                "received_monotonic_ns": score_time - 100_000_000,
                "source_message_index": 1,
                "segment_id": "segment",
                "is_valid": True,
                "quality_reason": "ok",
                "best_bid": 0.50,
                "best_ask": 0.52,
            }
        ]
    )
    metadata = pd.DataFrame(
        [
            {
                "metadata_event_id": "metadata",
                "token_id": "yes",
                "clock_boot_id": "boot",
                "received_monotonic_ns": score_time - 1_000_000_000,
                "condition_id": "condition",
                "minimum_tick_size": 0.01,
                "minimum_order_size": 5.0,
                "fee_rate": 0.05,
            }
        ]
    )
    events = pd.DataFrame(
        columns=[
            "canonical_event_id",
            "match_id",
            "current_game_number",
            "token_id",
            "clock_boot_id",
            "event_monotonic_ns",
        ]
    )

    orders = generate_stable_state_maker_orders(
        scores,
        books,
        metadata,
        events,
    )

    assert len(orders) == 1
    order = orders.iloc[0]
    assert order["strategy_name"] == "stable_state_discount_maker_v1"
    assert order["side"] == "BUY"
    assert order["price"] == 0.50
    assert order["size"] == 5.0
    assert order["fair_prob_lower"] < order["fair_prob"]
    assert order["conservative_edge"] >= 0.03
    assert len(order["maker_contract_hash"]) == 64


def test_recent_material_event_and_weak_lower_bound_reject_candidates():
    score_time = 10_000_000_000
    scores = pd.DataFrame(
        [
            {
                "match_id": "m1",
                "current_game_number": 1,
                "token_id": "yes",
                "clock_boot_id": "boot",
                "received_monotonic_ns": score_time,
                "fair_prob": 0.57,
                "fair_prob_se": 0.01,
                "fair_model_hash": "f" * 64,
                "settlement_equivalence_id": "m1-map1-yes",
                "settlement_rule_hash": "e" * 64,
            }
        ]
    )
    books = pd.DataFrame(
        [
            {
                "asset_id": "yes",
                "clock_boot_id": "boot",
                "received_monotonic_ns": score_time,
                "segment_id": "segment",
                "is_valid": True,
                "quality_reason": "ok",
                "best_bid": 0.50,
                "best_ask": 0.52,
            }
        ]
    )
    metadata = pd.DataFrame(
        [
            {
                "metadata_event_id": "metadata",
                "token_id": "yes",
                "clock_boot_id": "boot",
                "received_monotonic_ns": score_time - 1,
                "condition_id": "condition",
                "minimum_tick_size": 0.01,
                "minimum_order_size": 5.0,
            }
        ]
    )
    events = pd.DataFrame(
        [
            {
                "canonical_event_id": "event",
                "match_id": "m1",
                "current_game_number": 1,
                "token_id": "yes",
                "clock_boot_id": "boot",
                "event_monotonic_ns": score_time - 1_000_000_000,
            }
        ]
    )

    orders = generate_stable_state_maker_orders(
        scores,
        books,
        metadata,
        events,
        config=StableStateMakerConfig(minimum_edge=0.02),
    )

    assert orders.empty


def test_checked_in_strategy_config_matches_frozen_dataclass():
    checked_in = json.loads(
        Path("validation/maker/stable_state_discount_maker_v1.json").read_text(
            encoding="utf-8"
        )
    )

    assert checked_in == asdict(StableStateMakerConfig())
