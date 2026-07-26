from __future__ import annotations

import asyncio

from dota2bot.live_sources import (
    fetch_active_gamma_markets,
    fetch_clob_book,
    fetch_clob_market_info,
)


class FakeResponse:
    def __init__(self, *, status=200, payload=None, error=None):
        self.status = status
        self.payload = payload
        self.error = error

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def json(self):
        if self.error:
            raise self.error
        return self.payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)

    def get(self, *_args, **_kwargs):
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


def test_clob_http_error_is_typed():
    result = asyncio.run(
        fetch_clob_book(
            FakeSession([FakeResponse(status=429)]),
            "token",
        )
    )

    assert result.ok is False
    assert result.status == "http_error"
    assert result.http_status == 429
    assert result.error == "http_429"
    assert result.payload is None


def test_clob_empty_book_is_not_a_transport_failure():
    result = asyncio.run(
        fetch_clob_book(
            FakeSession([FakeResponse(payload={"bids": [], "asks": []})]),
            "token",
        )
    )

    assert result.ok is False
    assert result.status == "empty_book"
    assert result.http_status == 200


def test_clob_success_preserves_book_and_latency():
    result = asyncio.run(
        fetch_clob_book(
            FakeSession(
                [
                    FakeResponse(
                        payload={
                            "bids": [{"price": "0.40", "size": "10"}],
                            "asks": [{"price": "0.42", "size": "20"}],
                        }
                    )
                ]
            ),
            "token",
        )
    )

    assert result.ok is True
    assert result.status == "ok"
    assert result.payload["best_bid"] == 0.40
    assert result.payload["best_ask"] == 0.42
    assert result.payload["bid_level_count"] == 1
    assert result.payload["ask_level_count"] == 1
    assert result.payload["bids_json"] == '[{"price":0.4,"size":10.0}]'
    assert result.latency_ms is not None


def test_clob_market_info_normalizes_dynamic_execution_parameters():
    result = asyncio.run(
        fetch_clob_market_info(
            FakeSession(
                [
                    FakeResponse(
                        payload={
                            "t": [
                                {"t": "yes-token", "o": "Yes"},
                                {"t": "no-token", "o": "No"},
                            ],
                            "mos": 5,
                            "mts": 0.01,
                            "mbf": 0,
                            "tbf": 0,
                            "fd": {"r": 0.05, "e": 1, "to": True},
                            "rfqe": False,
                            "itode": True,
                            "ibce": True,
                            "oas": 2,
                        }
                    )
                ]
            ),
            "condition",
        )
    )

    assert result.ok is True
    assert result.payload["condition_id"] == "condition"
    assert result.payload["minimum_order_size"] == 5
    assert result.payload["minimum_tick_size"] == 0.01
    assert result.payload["fee_rate"] == 0.05
    assert result.payload["fee_exponent"] == 1
    assert result.payload["taker_only"] is True
    assert result.payload["taker_order_delay_enabled"] is True
    assert result.payload["tokens"][0] == {
        "token_id": "yes-token",
        "outcome": "Yes",
    }


def test_gamma_malformed_payload_is_typed():
    result = asyncio.run(
        fetch_active_gamma_markets(
            FakeSession(
                [
                    FakeResponse(payload={"not": "a list"}),
                    FakeResponse(payload={"also": "wrong"}),
                ]
            )
        )
    )

    assert result.ok is False
    assert result.status == "malformed_response"
    assert result.payload == []


def test_gamma_empty_success_is_distinct_from_failure():
    result = asyncio.run(
        fetch_active_gamma_markets(
            FakeSession([FakeResponse(payload=[]), FakeResponse(payload=[])])
        )
    )

    assert result.ok is True
    assert result.status == "ok"
    assert result.payload == []
