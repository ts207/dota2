from __future__ import annotations

import asyncio
import json

import pandas as pd

from dota2bot.microstructure_recorder import (
    _subscription_delta,
    normalize_market_message,
    run_microstructure_logger,
)


def test_full_book_event_preserves_every_level_and_exchange_timestamp():
    events, levels = normalize_market_message(
        {
            "event_type": "book",
            "market": "condition",
            "asset_id": "token",
            "timestamp": "1782753357257",
            "hash": "book-hash",
            "bids": [
                {"price": "0.40", "size": "10"},
                {"price": "0.42", "size": "20"},
            ],
            "asks": [
                {"price": "0.46", "size": "40"},
                {"price": "0.44", "size": "30"},
            ],
        },
        connection_id="connection",
        message_index=1,
        received_at_ns=1_782_753_357_300_000_000,
    )

    assert len(events) == 1
    event = events[0]
    assert event["event_type"] == "book"
    assert event["market_id"] == "condition"
    assert event["asset_id"] == "token"
    assert event["best_bid"] == 0.42
    assert event["best_ask"] == 0.44
    assert event["book_hash"] == "book-hash"
    assert event["exchange_timestamp_ns"] == 1_782_753_357_257_000_000
    assert event["exchange_latency_ms"] == 43.0
    assert [(row["side"], row["price"], row["level_rank"]) for row in levels] == [
        ("BID", 0.42, 1),
        ("BID", 0.40, 2),
        ("ASK", 0.44, 1),
        ("ASK", 0.46, 2),
    ]


def test_price_change_sdk_envelope_is_exploded_to_changed_levels():
    events, levels = normalize_market_message(
        {
            "topic": "market",
            "type": "price_change",
            "payload": {
                "market": "condition",
                "timestamp": "2026-07-25T00:00:00Z",
                "priceChanges": [
                    {
                        "tokenId": "yes-token",
                        "price": "0.51",
                        "size": "25",
                        "side": "BUY",
                        "hash": "yes-hash",
                        "bestBid": "0.51",
                        "bestAsk": "0.53",
                    },
                    {
                        "tokenId": "no-token",
                        "price": "0.47",
                        "size": "12",
                        "side": "SELL",
                        "hash": "no-hash",
                        "bestBid": "0.45",
                        "bestAsk": "0.47",
                    },
                ],
            },
        },
        connection_id="connection",
        message_index=2,
        received_at_ns=1_753_401_600_100_000_000,
    )

    assert [event["asset_id"] for event in events] == ["yes-token", "no-token"]
    assert [event["book_hash"] for event in events] == ["yes-hash", "no-hash"]
    assert [(row["asset_id"], row["side"], row["size"]) for row in levels] == [
        ("yes-token", "BID", 25.0),
        ("no-token", "ASK", 12.0),
    ]


def test_last_trade_preserves_fee_side_size_and_transaction():
    raw = json.dumps(
        {
            "event_type": "last_trade_price",
            "market": "condition",
            "asset_id": "token",
            "price": "0.61",
            "size": "15",
            "side": "SELL",
            "fee_rate_bps": "25",
            "transaction_hash": "0xtrade",
            "timestamp": "1782753357257",
        }
    )

    events, levels = normalize_market_message(
        raw,
        connection_id="connection",
        message_index=3,
        received_at_ns=1_782_753_357_300_000_000,
    )

    assert levels == []
    assert events[0]["price"] == 0.61
    assert events[0]["size"] == 15
    assert events[0]["side"] == "SELL"
    assert events[0]["fee_rate_bps"] == 25
    assert events[0]["transaction_hash"] == "0xtrade"


def test_initial_message_array_produces_stable_unique_event_ids():
    payload = [
        {
            "event_type": "book",
            "market": "condition",
            "asset_id": "yes",
            "bids": [{"price": "0.5", "size": "1"}],
            "asks": [{"price": "0.6", "size": "1"}],
        },
        {
            "event_type": "book",
            "market": "condition",
            "asset_id": "no",
            "bids": [{"price": "0.4", "size": "1"}],
            "asks": [{"price": "0.5", "size": "1"}],
        },
    ]

    first_events, _ = normalize_market_message(
        payload,
        connection_id="connection",
        message_index=1,
        received_at_ns=100,
    )
    second_events, _ = normalize_market_message(
        payload,
        connection_id="connection",
        message_index=1,
        received_at_ns=100,
    )

    assert len({event["event_id"] for event in first_events}) == 2
    assert [event["event_id"] for event in first_events] == [
        event["event_id"] for event in second_events
    ]


def test_subscription_refresh_diffs_tokens_without_reconnecting():
    refreshed, added, removed = _subscription_delta(
        [{"token_id": "keep"}, {"token_id": "remove"}],
        [{"token_id": "keep"}, {"token_id": "add", "condition_id": "condition"}],
    )

    assert added == ["add"]
    assert removed == ["remove"]
    assert sorted(refreshed) == ["add", "keep"]


def test_bounded_recorder_subscribes_with_custom_events_and_persists_parquet(
    tmp_path,
    monkeypatch,
):
    class FakeWebSocket:
        def __init__(self):
            self.sent = []
            self.messages = [
                json.dumps(
                    {
                        "event_type": "book",
                        "market": "condition",
                        "asset_id": "token",
                        "timestamp": "1782753357257",
                        "hash": "hash",
                        "bids": [{"price": "0.50", "size": "10"}],
                        "asks": [{"price": "0.52", "size": "12"}],
                    }
                )
            ]

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def send(self, payload):
            self.sent.append(payload)

        async def recv(self):
            return self.messages.pop(0)

    websocket = FakeWebSocket()
    monkeypatch.setattr(
        "dota2bot.microstructure_recorder.ws_connect",
        lambda *_args, **_kwargs: websocket,
    )

    async def no_metadata(**_kwargs):
        return 0

    async def no_reconcile(**_kwargs):
        return {
            "events": 0,
            "level_rows": 0,
            "connection_metrics": {
                "rest_books_ok": 0,
                "rest_books_failed": 0,
                "book_hash_matches": 0,
                "book_hash_mismatches": 0,
            },
        }

    monkeypatch.setattr(
        "dota2bot.microstructure_recorder.record_market_metadata",
        no_metadata,
    )
    monkeypatch.setattr(
        "dota2bot.microstructure_recorder.reconcile_rest_books",
        no_reconcile,
    )

    result = asyncio.run(
        run_microstructure_logger(
            logs_root=tmp_path,
            token_ids=["token"],
            max_events=1,
            flush_interval_sec=1,
        )
    )

    subscription = json.loads(websocket.sent[0])
    assert websocket.sent[1] == "PING"
    assert subscription == {
        "assets_ids": ["token"],
        "type": "market",
        "custom_feature_enabled": True,
    }
    assert result["messages"] == 1
    assert result["events"] == 1
    event_parts = list((tmp_path / "clob_market_events").glob("*.parquet"))
    level_parts = list((tmp_path / "clob_book_levels").glob("*.parquet"))
    reconstructed_parts = list(
        (tmp_path / "clob_reconstructed_books").glob("*.parquet")
    )
    assert len(event_parts) == 1
    assert len(level_parts) == 1
    assert len(reconstructed_parts) == 1
    event = pd.read_parquet(event_parts[0]).iloc[0]
    assert event["book_hash"] == "hash"
    assert event["best_bid"] == 0.50
    assert event["best_ask"] == 0.52
    reconstructed = pd.read_parquet(reconstructed_parts[0]).iloc[0]
    assert bool(reconstructed["is_valid"]) is True
    assert reconstructed["quality_reason"] == "ok"
