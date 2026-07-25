"""Full-depth Polymarket market-stream recorder for maker execution research."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable

import aiohttp
from websockets.asyncio.client import connect as ws_connect

from .book_reconstruction import OrderBookReconstructor
from .live_sources import (
    ExternalFetchResult,
    fetch_active_gamma_markets,
    fetch_clob_book,
    fetch_clob_market_info,
    filter_dota_gamma_markets,
    gamma_market_token_rows,
    utc_from_ns,
)
from .logging_store import MicrostructureLogs
from .market_state import load_market_sides
from .receive_clock import capture_receive_time
from .schemas import (
    MARKET_METADATA_COLUMNS,
    MICROSTRUCTURE_CONNECTION_COLUMNS,
    MICROSTRUCTURE_EVENT_COLUMNS,
    MICROSTRUCTURE_LEVEL_COLUMNS,
)


CLOB_MARKET_WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
MICROSTRUCTURE_SCHEMA_VERSION = "clob_microstructure_v3"


class PongTimeoutError(RuntimeError):
    """Raised when the application-level CLOB heartbeat is no longer live."""


async def run_microstructure_logger(
    *,
    logs_root: Path = Path("logs"),
    markets_path: Path = Path("datasets/clean_executable_backtest_dataset/clean_markets.parquet"),
    token_ids: Iterable[str] = (),
    discover_dota: bool = False,
    max_tokens: int | None = None,
    heartbeat_sec: float = 10.0,
    pong_timeout_sec: float = 25.0,
    rest_reconcile_sec: float = 60.0,
    subscription_refresh_sec: float = 300.0,
    flush_interval_sec: float = 30.0,
    reconnect_max_sec: float = 30.0,
    max_events: int | None = None,
    ws_url: str = CLOB_MARKET_WS_URL,
) -> dict[str, Any]:
    """Record public market events indefinitely, or until ``max_events``.

    Gamma discovery refreshes the token set in-place with the documented
    subscribe/unsubscribe operations. The WebSocket is not intentionally
    disconnected, so valid queue segments remain continuous for unchanged
    assets.
    """
    if heartbeat_sec <= 0:
        raise ValueError("heartbeat_sec must be positive")
    if pong_timeout_sec <= heartbeat_sec:
        raise ValueError("pong_timeout_sec must be greater than heartbeat_sec")
    if rest_reconcile_sec <= 0:
        raise ValueError("rest_reconcile_sec must be positive")
    if subscription_refresh_sec <= 0:
        raise ValueError("subscription_refresh_sec must be positive")
    explicit_tokens = sorted({str(token) for token in token_ids if str(token)})
    logs = MicrostructureLogs(root=logs_root)
    counters: dict[str, Any] = {
        "connections": 0,
        "reconnects": 0,
        "messages": 0,
        "events": 0,
        "level_rows": 0,
        "rest_reconciliations": 0,
        "metadata_rows": 0,
        "unknown_events": 0,
        "reconstructed_states": 0,
        "invalid_reconstructed_states": 0,
        "schema_version": MICROSTRUCTURE_SCHEMA_VERSION,
    }
    attempt = 0
    disconnected_at_ns: int | None = None
    last_flush_ns = time.time_ns()
    timeout = aiohttp.ClientTimeout(total=10)

    async with aiohttp.ClientSession(timeout=timeout) as session:
        try:
            while max_events is None or counters["events"] < max_events:
                subscriptions_result = await resolve_subscriptions(
                    session=session,
                    markets_path=markets_path,
                    explicit_tokens=explicit_tokens,
                    discover_dota=discover_dota,
                    max_tokens=max_tokens,
                )
                if not subscriptions_result.ok:
                    now_ns = time.time_ns()
                    logs.connections.append(
                        _connection_row(
                            connection_id=None,
                            event_type="subscription_discovery_error",
                            received_at_ns=now_ns,
                            attempt=attempt,
                            subscriptions=[],
                            error=subscriptions_result.error or subscriptions_result.status,
                        )
                    )
                    logs.flush()
                    if max_events is not None:
                        raise RuntimeError(
                            f"subscription discovery failed: {subscriptions_result.error}"
                        )
                    await asyncio.sleep(_backoff(attempt, reconnect_max_sec))
                    attempt += 1
                    continue

                subscriptions = subscriptions_result.payload
                if not subscriptions:
                    now_ns = time.time_ns()
                    logs.connections.append(
                        _connection_row(
                            connection_id=None,
                            event_type="healthy_idle_no_tokens",
                            received_at_ns=now_ns,
                            attempt=attempt,
                            subscriptions=[],
                        )
                    )
                    logs.flush()
                    if max_events is not None:
                        return counters
                    await asyncio.sleep(min(subscription_refresh_sec, reconnect_max_sec))
                    continue

                metadata_rows = await record_market_metadata(
                    session=session,
                    subscriptions=subscriptions,
                    logs=logs,
                )
                counters["metadata_rows"] += metadata_rows
                connection_id = f"W_{uuid.uuid4().hex}"
                connected_at = capture_receive_time()
                connected_at_ns = connected_at.wall_ns
                gap_duration_ms = (
                    (connected_at_ns - disconnected_at_ns) / 1_000_000.0
                    if disconnected_at_ns is not None
                    else None
                )
                reconstructor = OrderBookReconstructor()
                try:
                    async with ws_connect(
                        ws_url,
                        ping_interval=None,
                        close_timeout=5,
                        max_queue=4096,
                    ) as websocket:
                        counters["connections"] += 1
                        if attempt:
                            counters["reconnects"] += 1
                        logs.connections.append(
                            _connection_row(
                                connection_id=connection_id,
                                event_type="connected",
                                received_at_ns=connected_at_ns,
                                received_monotonic_ns=connected_at.monotonic_ns,
                                clock_boot_id=connected_at.clock_id,
                                attempt=attempt,
                                subscriptions=subscriptions,
                                gap_started_at_ns=disconnected_at_ns,
                                gap_duration_ms=gap_duration_ms,
                            )
                        )
                        await websocket.send(
                            json.dumps(
                                {
                                    "assets_ids": [row["token_id"] for row in subscriptions],
                                    "type": "market",
                                    "custom_feature_enabled": True,
                                },
                                separators=(",", ":"),
                            )
                        )
                        logs.connections.append(
                            _connection_row(
                                connection_id=connection_id,
                                event_type="subscribed",
                                received_at_ns=time.time_ns(),
                                attempt=attempt,
                                subscriptions=subscriptions,
                            )
                        )
                        attempt = 0
                        disconnected_at_ns = None
                        ws_book_hashes: dict[str, str] = {}
                        last_subscription_refresh = time.monotonic()
                        last_ping = 0.0
                        outstanding_ping_monotonic: float | None = None
                        last_reconcile = 0.0
                        last_message_ns: int | None = None
                        message_index = 0

                        while max_events is None or counters["events"] < max_events:
                            now = time.monotonic()
                            if now - last_subscription_refresh >= subscription_refresh_sec:
                                refresh = await resolve_subscriptions(
                                    session=session,
                                    markets_path=markets_path,
                                    explicit_tokens=explicit_tokens,
                                    discover_dota=discover_dota,
                                    max_tokens=max_tokens,
                                )
                                refresh_time = capture_receive_time()
                                if not refresh.ok:
                                    logs.connections.append(
                                        _connection_row(
                                            connection_id=connection_id,
                                            event_type="subscription_refresh_error",
                                            received_at_ns=refresh_time.wall_ns,
                                            received_monotonic_ns=refresh_time.monotonic_ns,
                                            clock_boot_id=refresh_time.clock_id,
                                            attempt=attempt,
                                            subscriptions=subscriptions,
                                            last_message_ns=last_message_ns,
                                            error=refresh.error or refresh.status,
                                        )
                                    )
                                else:
                                    refreshed_by_token, added, removed = (
                                        _subscription_delta(
                                            subscriptions,
                                            refresh.payload,
                                        )
                                    )
                                    if added:
                                        await websocket.send(
                                            json.dumps(
                                                {
                                                    "operation": "subscribe",
                                                    "assets_ids": added,
                                                },
                                                separators=(",", ":"),
                                            )
                                        )
                                        added_metadata = await record_market_metadata(
                                            session=session,
                                            subscriptions=[
                                                refreshed_by_token[token] for token in added
                                            ],
                                            logs=logs,
                                        )
                                        counters["metadata_rows"] += added_metadata
                                    if removed:
                                        await websocket.send(
                                            json.dumps(
                                                {
                                                    "operation": "unsubscribe",
                                                    "assets_ids": removed,
                                                },
                                                separators=(",", ":"),
                                            )
                                        )
                                        invalidations = reconstructor.invalidate(
                                            asset_ids=removed,
                                            reason="token_unsubscribed",
                                            connection_id=connection_id,
                                            received_at_ns=refresh_time.wall_ns,
                                            received_monotonic_ns=refresh_time.monotonic_ns,
                                            clock_boot_id=refresh_time.clock_id,
                                        )
                                        logs.reconstructed_books.extend(invalidations)
                                        counters["reconstructed_states"] += len(invalidations)
                                        counters["invalid_reconstructed_states"] += len(
                                            invalidations
                                        )
                                        for token in removed:
                                            ws_book_hashes.pop(token, None)
                                    subscriptions = [
                                        refreshed_by_token[token]
                                        for token in sorted(refreshed_by_token)
                                    ]
                                    logs.connections.append(
                                        _connection_row(
                                            connection_id=connection_id,
                                            event_type="subscription_refresh",
                                            received_at_ns=refresh_time.wall_ns,
                                            received_monotonic_ns=refresh_time.monotonic_ns,
                                            clock_boot_id=refresh_time.clock_id,
                                            attempt=attempt,
                                            subscriptions=subscriptions,
                                            last_message_ns=last_message_ns,
                                            subscribed_tokens=len(added),
                                            unsubscribed_tokens=len(removed),
                                        )
                                    )
                                last_subscription_refresh = time.monotonic()
                            if (
                                outstanding_ping_monotonic is not None
                                and now - outstanding_ping_monotonic >= pong_timeout_sec
                            ):
                                raise PongTimeoutError(
                                    "market WebSocket did not answer application heartbeat"
                                )
                            if (
                                outstanding_ping_monotonic is None
                                and now - last_ping >= heartbeat_sec
                            ):
                                await websocket.send("PING")
                                last_ping = now
                                outstanding_ping_monotonic = now
                                ping_time = capture_receive_time()
                                logs.connections.append(
                                    _connection_row(
                                        connection_id=connection_id,
                                        event_type="ping",
                                        received_at_ns=ping_time.wall_ns,
                                        received_monotonic_ns=ping_time.monotonic_ns,
                                        clock_boot_id=ping_time.clock_id,
                                        attempt=attempt,
                                        subscriptions=subscriptions,
                                        last_message_ns=last_message_ns,
                                    )
                                )
                            if now - last_reconcile >= rest_reconcile_sec:
                                reconcile = await reconcile_rest_books(
                                    session=session,
                                    subscriptions=subscriptions,
                                    logs=logs,
                                    connection_id=connection_id,
                                    ws_book_hashes=ws_book_hashes,
                                    reconstructor=reconstructor,
                                )
                                counters["rest_reconciliations"] += 1
                                counters["events"] += reconcile["events"]
                                counters["level_rows"] += reconcile["level_rows"]
                                counters["reconstructed_states"] += reconcile.get(
                                    "reconstructed_states", 0
                                )
                                counters["invalid_reconstructed_states"] += reconcile.get(
                                    "invalid_reconstructed_states", 0
                                )
                                mismatch_tokens = reconcile.get(
                                    "mismatched_asset_ids", []
                                )
                                if mismatch_tokens:
                                    await websocket.send(
                                        json.dumps(
                                            {
                                                "operation": "unsubscribe",
                                                "assets_ids": mismatch_tokens,
                                            },
                                            separators=(",", ":"),
                                        )
                                    )
                                    await websocket.send(
                                        json.dumps(
                                            {
                                                "operation": "subscribe",
                                                "assets_ids": mismatch_tokens,
                                            },
                                            separators=(",", ":"),
                                        )
                                    )
                                logs.connections.append(
                                    _connection_row(
                                        connection_id=connection_id,
                                        event_type="rest_reconciliation",
                                        received_at_ns=time.time_ns(),
                                        attempt=attempt,
                                        subscriptions=subscriptions,
                                        last_message_ns=last_message_ns,
                                        **reconcile["connection_metrics"],
                                    )
                                )
                                last_reconcile = time.monotonic()
                                if max_events is not None and counters["events"] >= max_events:
                                    break
                            try:
                                raw = await asyncio.wait_for(websocket.recv(), timeout=1.0)
                            except asyncio.TimeoutError:
                                raw = None
                            if raw is not None:
                                received = capture_receive_time()
                                received_at_ns = received.wall_ns
                                heartbeat_frame = (
                                    raw.decode("utf-8") if isinstance(raw, bytes) else raw
                                )
                                if heartbeat_frame == "PONG":
                                    outstanding_ping_monotonic = None
                                    logs.connections.append(
                                        _connection_row(
                                            connection_id=connection_id,
                                            event_type="pong",
                                            received_at_ns=received_at_ns,
                                            received_monotonic_ns=received.monotonic_ns,
                                            clock_boot_id=received.clock_id,
                                            attempt=attempt,
                                            subscriptions=subscriptions,
                                            last_message_ns=last_message_ns,
                                        )
                                    )
                                else:
                                    message_index += 1
                                    events, levels = normalize_market_message(
                                        raw,
                                        connection_id=connection_id,
                                        message_index=message_index,
                                        received_at_ns=received_at_ns,
                                        received_monotonic_ns=received.monotonic_ns,
                                        clock_boot_id=received.clock_id,
                                    )
                                    levels_by_event = _levels_by_event(levels)
                                    for event in events:
                                        logs.events.append(event)
                                        if (
                                            event["event_type"] in {"book", "price_change"}
                                            and event.get("book_hash")
                                        ):
                                            ws_book_hashes[str(event.get("asset_id") or "")] = str(
                                                event["book_hash"]
                                            )
                                        state = reconstructor.apply(
                                            event,
                                            levels_by_event.get(str(event.get("event_id")), []),
                                        )
                                        if state is not None:
                                            logs.reconstructed_books.append(state)
                                            counters["reconstructed_states"] += 1
                                            if not state["is_valid"]:
                                                counters["invalid_reconstructed_states"] += 1
                                        if event["event_type"] == "unknown":
                                            counters["unknown_events"] += 1
                                    logs.levels.extend(levels)
                                    counters["messages"] += 1
                                    counters["events"] += len(events)
                                    counters["level_rows"] += len(levels)
                                    last_message_ns = received_at_ns
                            now_ns = time.time_ns()
                            if now_ns - last_flush_ns >= int(flush_interval_sec * 1_000_000_000):
                                logs.flush()
                                last_flush_ns = now_ns
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - reconnect is the recovery boundary
                    disconnected_at = capture_receive_time()
                    disconnected_at_ns = disconnected_at.wall_ns
                    invalidation_reason = (
                        "missing_pong"
                        if isinstance(exc, PongTimeoutError)
                        else "connection_gap"
                    )
                    invalidations = reconstructor.invalidate(
                        asset_ids=[row["token_id"] for row in subscriptions],
                        reason=invalidation_reason,
                        connection_id=connection_id,
                        received_at_ns=disconnected_at.wall_ns,
                        received_monotonic_ns=disconnected_at.monotonic_ns,
                        clock_boot_id=disconnected_at.clock_id,
                    )
                    logs.reconstructed_books.extend(invalidations)
                    counters["reconstructed_states"] += len(invalidations)
                    counters["invalid_reconstructed_states"] += len(invalidations)
                    logs.connections.append(
                        _connection_row(
                            connection_id=connection_id,
                            event_type="disconnected",
                            received_at_ns=disconnected_at_ns,
                            received_monotonic_ns=disconnected_at.monotonic_ns,
                            clock_boot_id=disconnected_at.clock_id,
                            attempt=attempt,
                            subscriptions=subscriptions,
                            error=f"{type(exc).__name__}: {exc}",
                        )
                    )
                    logs.flush()
                    if max_events is not None and counters["events"] == 0:
                        raise
                    attempt += 1
                    await asyncio.sleep(_backoff(attempt, reconnect_max_sec))
                    continue

                if max_events is not None and counters["events"] >= max_events:
                    continue
                # A clean WebSocket context exit is unexpected because token
                # refreshes happen in-place. Treat it as a real gap and let the
                # outer loop reconnect with bounded backoff.
                disconnected_at = capture_receive_time()
                disconnected_at_ns = disconnected_at.wall_ns
                invalidations = reconstructor.invalidate(
                    asset_ids=[row["token_id"] for row in subscriptions],
                    reason="connection_closed",
                    connection_id=connection_id,
                    received_at_ns=disconnected_at.wall_ns,
                    received_monotonic_ns=disconnected_at.monotonic_ns,
                    clock_boot_id=disconnected_at.clock_id,
                )
                logs.reconstructed_books.extend(invalidations)
                counters["reconstructed_states"] += len(invalidations)
                counters["invalid_reconstructed_states"] += len(invalidations)
                logs.connections.append(
                    _connection_row(
                        connection_id=connection_id,
                        event_type="disconnected_clean",
                        received_at_ns=disconnected_at.wall_ns,
                        received_monotonic_ns=disconnected_at.monotonic_ns,
                        clock_boot_id=disconnected_at.clock_id,
                        attempt=attempt,
                        subscriptions=subscriptions,
                    )
                )
                logs.flush()
                attempt += 1
                await asyncio.sleep(_backoff(attempt, reconnect_max_sec))
                continue
        finally:
            logs.flush()
    return counters


async def resolve_subscriptions(
    *,
    session: aiohttp.ClientSession,
    markets_path: Path,
    explicit_tokens: list[str],
    discover_dota: bool,
    max_tokens: int | None,
) -> ExternalFetchResult[list[dict[str, str]]]:
    start_ns = time.time_ns()
    if explicit_tokens:
        rows = [
            {
                "token_id": token,
                "condition_id": "",
                "market_id": "",
                "outcome": "",
            }
            for token in explicit_tokens
        ]
        return _subscription_result(rows, start_ns=start_ns, max_tokens=max_tokens)
    if discover_dota:
        gamma = await fetch_active_gamma_markets(session)
        if not gamma.ok:
            return ExternalFetchResult(
                payload=[],
                source=gamma.source,
                ok=False,
                status=gamma.status,
                http_status=gamma.http_status,
                error=gamma.error,
                latency_ms=gamma.latency_ms,
            )
        rows = gamma_market_token_rows(filter_dota_gamma_markets(gamma.payload))
        subscriptions = [
            {
                "token_id": str(row["token_id"]),
                "condition_id": str(row.get("condition_id") or ""),
                "market_id": str(row.get("market_id") or ""),
                "outcome": str(row.get("side") or ""),
            }
            for row in rows
            if row.get("token_id")
        ]
        return _subscription_result(
            subscriptions,
            start_ns=start_ns,
            max_tokens=max_tokens,
            source="polymarket_gamma_dota",
        )

    markets = load_market_sides(markets_path)
    subscriptions = [
        {
            "token_id": str(row.get("token_id") or ""),
            "condition_id": str(row.get("condition_id") or ""),
            "market_id": str(row.get("market_id") or ""),
            "outcome": str(row.get("side") or ""),
        }
        for row in markets.to_dict(orient="records")
        if row.get("token_id")
    ]
    return _subscription_result(
        subscriptions,
        start_ns=start_ns,
        max_tokens=max_tokens,
        source="market_parquet",
    )


def normalize_market_message(
    raw: str | bytes | dict[str, Any] | list[Any],
    *,
    connection_id: str,
    message_index: int,
    received_at_ns: int | None = None,
    received_monotonic_ns: int | None = None,
    clock_boot_id: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Normalize both raw CLOB frames and SDK-style topic envelopes."""
    if received_at_ns is None or received_monotonic_ns is None:
        received = capture_receive_time()
        received_at_ns = received_at_ns or received.wall_ns
        received_monotonic_ns = received_monotonic_ns or received.monotonic_ns
        clock_boot_id = clock_boot_id if clock_boot_id is not None else received.clock_id
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8")
    if isinstance(raw, str):
        decoded = json.loads(raw)
    else:
        decoded = raw
    if isinstance(decoded, list):
        events: list[dict[str, Any]] = []
        levels: list[dict[str, Any]] = []
        for offset, item in enumerate(decoded):
            item_events, item_levels = normalize_market_message(
                item,
                connection_id=connection_id,
                message_index=message_index * 10_000 + offset,
                received_at_ns=received_at_ns,
                received_monotonic_ns=received_monotonic_ns,
                clock_boot_id=clock_boot_id,
            )
            events.extend(item_events)
            levels.extend(item_levels)
        return events, levels
    if not isinstance(decoded, dict):
        raise ValueError("market WebSocket message must decode to an object or list")

    event_type = str(decoded.get("event_type") or decoded.get("type") or "unknown")
    payload = decoded.get("payload") if isinstance(decoded.get("payload"), dict) else decoded
    raw_json = json.dumps(decoded, separators=(",", ":"), sort_keys=True)
    market_id = str(_first(payload, "market", "condition_id", "conditionId") or "")
    exchange_timestamp = _first(payload, "timestamp")
    exchange_timestamp_ns = _timestamp_ns(exchange_timestamp)
    base = {
        "connection_id": connection_id,
        "message_index": message_index,
        "event_type": event_type,
        "market_id": market_id,
        "received_at_utc": utc_from_ns(received_at_ns),
        "received_at_ns": received_at_ns,
        "received_monotonic_ns": received_monotonic_ns,
        "clock_boot_id": clock_boot_id,
        "exchange_timestamp": exchange_timestamp,
        "exchange_timestamp_ns": exchange_timestamp_ns,
        "exchange_latency_ms": (
            (received_at_ns - exchange_timestamp_ns) / 1_000_000.0
            if exchange_timestamp_ns is not None
            else None
        ),
        "raw_json": raw_json,
        "source": "polymarket_clob_ws",
    }
    if event_type == "price_change":
        changes = _first(payload, "price_changes", "priceChanges") or []
        events = []
        levels = []
        for offset, change in enumerate(changes):
            if not isinstance(change, dict):
                continue
            event, change_levels = _normalize_single_event(
                base,
                change,
                raw_json=raw_json,
                event_offset=offset,
            )
            events.append(event)
            levels.extend(change_levels)
        if events:
            return events, levels
    event, levels = _normalize_single_event(
        base,
        payload,
        raw_json=raw_json,
        event_offset=0,
    )
    return [event], levels


async def record_market_metadata(
    *,
    session: aiohttp.ClientSession,
    subscriptions: list[dict[str, str]],
    logs: MicrostructureLogs,
) -> int:
    condition_ids = sorted(
        {row["condition_id"] for row in subscriptions if row.get("condition_id")}
    )
    results = await asyncio.gather(
        *(fetch_clob_market_info(session, condition_id) for condition_id in condition_ids)
    )
    written = 0
    for result in results:
        if not result.ok or not result.payload:
            continue
        info = result.payload
        tokens = info.get("tokens") or [{"token_id": "", "outcome": ""}]
        for token in tokens:
            payload = {
                "metadata_event_id": _stable_id(
                    "metadata",
                    info["condition_id"],
                    token.get("token_id"),
                    info["received_at_ns"],
                ),
                "condition_id": info["condition_id"],
                "token_id": token.get("token_id"),
                "outcome": token.get("outcome"),
                **{key: value for key, value in info.items() if key != "tokens"},
            }
            logs.metadata.append(
                {column: payload.get(column) for column in MARKET_METADATA_COLUMNS}
            )
            written += 1
    return written


async def reconcile_rest_books(
    *,
    session: aiohttp.ClientSession,
    subscriptions: list[dict[str, str]],
    logs: MicrostructureLogs,
    connection_id: str,
    ws_book_hashes: dict[str, str],
    reconstructor: OrderBookReconstructor | None = None,
) -> dict[str, Any]:
    results = await asyncio.gather(
        *(fetch_clob_book(session, row["token_id"]) for row in subscriptions)
    )
    events = 0
    level_rows = 0
    ok = 0
    failed = 0
    matches = 0
    mismatches = 0
    reconstructed_states = 0
    invalid_reconstructed_states = 0
    mismatched_asset_ids: list[str] = []
    for result in results:
        if not result.ok or not result.payload:
            failed += 1
            continue
        ok += 1
        book = result.payload
        event, levels = _rest_book_event(
            book,
            connection_id=connection_id,
        )
        logs.events.append(event)
        logs.levels.extend(levels)
        if reconstructor is not None:
            state = reconstructor.apply(event, levels)
            if state is not None:
                logs.reconstructed_books.append(state)
                reconstructed_states += 1
                if not state["is_valid"]:
                    invalid_reconstructed_states += 1
        events += 1
        level_rows += len(levels)
        asset_id = str(book.get("asset_id") or "")
        rest_hash = book.get("book_hash")
        ws_hash = ws_book_hashes.get(asset_id)
        if rest_hash and ws_hash:
            if str(rest_hash) == str(ws_hash):
                matches += 1
            else:
                mismatches += 1
                mismatched_asset_ids.append(asset_id)
    return {
        "events": events,
        "level_rows": level_rows,
        "connection_metrics": {
            "rest_books_ok": ok,
            "rest_books_failed": failed,
            "book_hash_matches": matches,
            "book_hash_mismatches": mismatches,
        },
        "reconstructed_states": reconstructed_states,
        "invalid_reconstructed_states": invalid_reconstructed_states,
        "mismatched_asset_ids": sorted(set(mismatched_asset_ids)),
    }


def add_microstructure_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--logs-root", default="logs")
    parser.add_argument(
        "--markets",
        default="datasets/clean_executable_backtest_dataset/clean_markets.parquet",
    )
    parser.add_argument("--token-id", action="append", default=[])
    parser.add_argument("--discover-dota", action="store_true")
    parser.add_argument("--max-tokens", type=int, default=None)
    parser.add_argument("--heartbeat-sec", type=float, default=10.0)
    parser.add_argument("--pong-timeout-sec", type=float, default=25.0)
    parser.add_argument("--rest-reconcile-sec", type=float, default=60.0)
    parser.add_argument("--subscription-refresh-sec", type=float, default=300.0)
    parser.add_argument("--flush-interval-sec", type=float, default=30.0)
    parser.add_argument("--reconnect-max-sec", type=float, default=30.0)
    parser.add_argument("--max-events", type=int, default=None)
    parser.add_argument("--ws-url", default=CLOB_MARKET_WS_URL)


def _normalize_single_event(
    base: dict[str, Any],
    payload: dict[str, Any],
    *,
    raw_json: str,
    event_offset: int,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    event_type = base["event_type"]
    asset_id = str(_first(payload, "asset_id", "token_id", "tokenId") or "")
    bids = _levels(_first(payload, "bids") or [], reverse=True)
    asks = _levels(_first(payload, "asks") or [], reverse=False)
    best_bid = _number(_first(payload, "best_bid", "bestBid"))
    best_ask = _number(_first(payload, "best_ask", "bestAsk"))
    if best_bid is None and bids:
        best_bid = bids[0]["price"]
    if best_ask is None and asks:
        best_ask = asks[0]["price"]
    spread = _number(_first(payload, "spread"))
    if spread is None and best_bid is not None and best_ask is not None:
        spread = best_ask - best_bid
    book_hash = _first(payload, "hash")
    event_id = _stable_id(
        base["connection_id"],
        base["message_index"],
        event_offset,
        event_type,
        asset_id,
        book_hash,
        raw_json,
    )
    event = {
        **base,
        "event_id": event_id,
        "message_index": int(base["message_index"]) * 10_000 + event_offset,
        "asset_id": asset_id,
        "book_hash": book_hash,
        "side": _first(payload, "side"),
        "price": _number(_first(payload, "price")),
        "size": _number(_first(payload, "size")),
        "best_bid": best_bid,
        "best_ask": best_ask,
        "spread": spread,
        "fee_rate_bps": _number(_first(payload, "fee_rate_bps", "feeRateBps")),
        "transaction_hash": _first(payload, "transaction_hash", "transactionHash"),
        "old_tick_size": _number(_first(payload, "old_tick_size", "oldTickSize")),
        "new_tick_size": _number(_first(payload, "new_tick_size", "newTickSize")),
        "bid_level_count": len(bids),
        "ask_level_count": len(asks),
    }
    event = {column: event.get(column) for column in MICROSTRUCTURE_EVENT_COLUMNS}
    level_rows: list[dict[str, Any]] = []
    for side, side_levels in (("BID", bids), ("ASK", asks)):
        for rank, level in enumerate(side_levels, start=1):
            level_rows.append(
                _level_row(
                    event=event,
                    side=side,
                    price=level["price"],
                    size=level["size"],
                    rank=rank,
                    source="polymarket_clob_ws",
                )
            )
    if event_type == "price_change" and event["price"] is not None:
        side = "BID" if str(event["side"]).upper() == "BUY" else "ASK"
        level_rows.append(
            _level_row(
                event=event,
                side=side,
                price=event["price"],
                size=event["size"],
                rank=None,
                source="polymarket_clob_ws",
            )
        )
    return event, level_rows


def _rest_book_event(
    book: dict[str, Any],
    *,
    connection_id: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    received_at_ns = int(book["received_at_ns"])
    exchange_timestamp = book.get("exchange_timestamp")
    exchange_timestamp_ns = _timestamp_ns(exchange_timestamp)
    event_id = _stable_id(
        connection_id,
        "rest",
        book.get("asset_id"),
        received_at_ns,
        book.get("book_hash"),
    )
    event = {
        "event_id": event_id,
        "connection_id": connection_id,
        "message_index": None,
        "event_type": "rest_reconciliation_book",
        "market_id": book.get("market_id"),
        "asset_id": book.get("asset_id"),
        "received_at_utc": book.get("received_at_utc"),
        "received_at_ns": received_at_ns,
        "received_monotonic_ns": book.get("received_monotonic_ns"),
        "clock_boot_id": book.get("clock_boot_id"),
        "exchange_timestamp": exchange_timestamp,
        "exchange_timestamp_ns": exchange_timestamp_ns,
        "exchange_latency_ms": (
            (received_at_ns - exchange_timestamp_ns) / 1_000_000.0
            if exchange_timestamp_ns is not None
            else None
        ),
        "book_hash": book.get("book_hash"),
        "best_bid": book.get("best_bid"),
        "best_ask": book.get("best_ask"),
        "spread": book.get("spread"),
        "bid_level_count": book.get("bid_level_count"),
        "ask_level_count": book.get("ask_level_count"),
        "raw_json": json.dumps(book, separators=(",", ":"), sort_keys=True),
        "source": "polymarket_clob_rest_reconcile",
    }
    event = {column: event.get(column) for column in MICROSTRUCTURE_EVENT_COLUMNS}
    levels: list[dict[str, Any]] = []
    for side, key in (("BID", "bids_json"), ("ASK", "asks_json")):
        decoded = json.loads(book.get(key) or "[]")
        for rank, level in enumerate(decoded, start=1):
            levels.append(
                _level_row(
                    event=event,
                    side=side,
                    price=level.get("price"),
                    size=level.get("size"),
                    rank=rank,
                    source="polymarket_clob_rest_reconcile",
                )
            )
    return event, levels


def _level_row(
    *,
    event: dict[str, Any],
    side: str,
    price: float | None,
    size: float | None,
    rank: int | None,
    source: str,
) -> dict[str, Any]:
    row = {
        "event_id": event.get("event_id"),
        "connection_id": event.get("connection_id"),
        "event_type": event.get("event_type"),
        "market_id": event.get("market_id"),
        "asset_id": event.get("asset_id"),
        "received_at_utc": event.get("received_at_utc"),
        "received_at_ns": event.get("received_at_ns"),
        "received_monotonic_ns": event.get("received_monotonic_ns"),
        "clock_boot_id": event.get("clock_boot_id"),
        "exchange_timestamp_ns": event.get("exchange_timestamp_ns"),
        "book_hash": event.get("book_hash"),
        "side": side,
        "price": price,
        "size": size,
        "level_rank": rank,
        "is_best": rank == 1 if rank is not None else None,
        "source": source,
    }
    return {column: row.get(column) for column in MICROSTRUCTURE_LEVEL_COLUMNS}


def _connection_row(
    *,
    connection_id: str | None,
    event_type: str,
    received_at_ns: int,
    received_monotonic_ns: int | None = None,
    clock_boot_id: str | None = None,
    attempt: int,
    subscriptions: list[dict[str, str]],
    gap_started_at_ns: int | None = None,
    gap_duration_ms: float | None = None,
    last_message_ns: int | None = None,
    rest_books_ok: int | None = None,
    rest_books_failed: int | None = None,
    book_hash_matches: int | None = None,
    book_hash_mismatches: int | None = None,
    subscribed_tokens: int | None = None,
    unsubscribed_tokens: int | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    row = {
        "connection_event_id": _stable_id(
            "connection",
            connection_id,
            event_type,
            received_at_ns,
            attempt,
        ),
        "connection_id": connection_id,
        "event_type": event_type,
        "received_at_utc": utc_from_ns(received_at_ns),
        "received_at_ns": received_at_ns,
        "received_monotonic_ns": received_monotonic_ns,
        "clock_boot_id": clock_boot_id,
        "attempt": attempt,
        "token_count": len(subscriptions),
        "condition_count": len(
            {row["condition_id"] for row in subscriptions if row.get("condition_id")}
        ),
        "gap_started_at_ns": gap_started_at_ns,
        "gap_duration_ms": gap_duration_ms,
        "last_message_age_ms": (
            (received_at_ns - last_message_ns) / 1_000_000.0
            if last_message_ns is not None
            else None
        ),
        "rest_books_ok": rest_books_ok,
        "rest_books_failed": rest_books_failed,
        "book_hash_matches": book_hash_matches,
        "book_hash_mismatches": book_hash_mismatches,
        "subscribed_tokens": subscribed_tokens,
        "unsubscribed_tokens": unsubscribed_tokens,
        "error": error,
    }
    return {column: row.get(column) for column in MICROSTRUCTURE_CONNECTION_COLUMNS}


def _subscription_result(
    subscriptions: list[dict[str, str]],
    *,
    start_ns: int,
    max_tokens: int | None,
    source: str = "explicit_tokens",
) -> ExternalFetchResult[list[dict[str, str]]]:
    deduplicated = {
        str(row["token_id"]): {
            "token_id": str(row["token_id"]),
            "condition_id": str(row.get("condition_id") or ""),
            "market_id": str(row.get("market_id") or ""),
            "outcome": str(row.get("outcome") or ""),
        }
        for row in subscriptions
        if row.get("token_id")
    }
    rows = [deduplicated[token] for token in sorted(deduplicated)]
    if max_tokens is not None:
        rows = rows[:max_tokens]
    return ExternalFetchResult(
        payload=rows,
        source=source,
        ok=True,
        status="ok",
        http_status=200,
        latency_ms=(time.time_ns() - start_ns) / 1_000_000.0,
    )


def _levels(levels: Any, *, reverse: bool) -> list[dict[str, float]]:
    parsed: list[dict[str, float]] = []
    if not isinstance(levels, list):
        return parsed
    for level in levels:
        if not isinstance(level, dict):
            continue
        price = _number(level.get("price"))
        size = _number(level.get("size"))
        if price is None or size is None or size < 0:
            continue
        parsed.append({"price": price, "size": size})
    return sorted(parsed, key=lambda level: level["price"], reverse=reverse)


def _timestamp_ns(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        numeric = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int(parsed.timestamp() * 1_000_000_000)
    magnitude = abs(numeric)
    if magnitude >= Decimal("1e17"):
        return int(numeric)
    if magnitude >= Decimal("1e14"):
        return int(numeric * Decimal("1000"))
    if magnitude >= Decimal("1e11"):
        return int(numeric * Decimal("1000000"))
    return int(numeric * Decimal("1000000000"))


def _first(mapping: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return None


def _number(value: Any) -> float | None:
    try:
        if value in (None, ""):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _stable_id(*parts: Any) -> str:
    encoded = "|".join("" if part is None else str(part) for part in parts)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _backoff(attempt: int, maximum: float) -> float:
    return min(maximum, max(1.0, 2.0 ** min(attempt, 10)))


def _levels_by_event(
    levels: Iterable[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for level in levels:
        grouped.setdefault(str(level.get("event_id") or ""), []).append(level)
    return grouped


def _subscription_delta(
    current: list[dict[str, str]],
    refreshed: list[dict[str, str]],
) -> tuple[dict[str, dict[str, str]], list[str], list[str]]:
    current_tokens = {
        str(row["token_id"]) for row in current if row.get("token_id")
    }
    refreshed_by_token = {
        str(row["token_id"]): row for row in refreshed if row.get("token_id")
    }
    refreshed_tokens = set(refreshed_by_token)
    return (
        refreshed_by_token,
        sorted(refreshed_tokens - current_tokens),
        sorted(current_tokens - refreshed_tokens),
    )
