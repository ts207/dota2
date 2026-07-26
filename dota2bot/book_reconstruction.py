"""Deterministic, fail-closed reconstruction of Polymarket full-depth books."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Iterable

from .schemas import RECONSTRUCTED_BOOK_COLUMNS


BOOK_RECONSTRUCTION_VERSION = "clob_book_reconstruction_v2"
_MUTATING_EVENTS = {"book", "price_change"}


@dataclass
class _AssetBook:
    market_id: str = ""
    bids: dict[float, float] = field(default_factory=dict)
    asks: dict[float, float] = field(default_factory=dict)
    valid: bool = False
    quality_reason: str = "awaiting_ws_snapshot"
    segment_id: str = ""
    book_hash: str | None = None
    last_order_key: tuple[int, int] | None = None


class OrderBookReconstructor:
    """Apply absolute price-level updates only after a trusted WS snapshot.

    Every connection gap, ordering violation, quote inconsistency, or REST hash
    mismatch invalidates the affected asset until a new full WebSocket ``book``
    snapshot arrives. REST snapshots are corroboration only; they never seed a
    queue-research segment because their request overlaps later WS updates.
    """

    def __init__(self) -> None:
        self._books: dict[str, _AssetBook] = {}

    def apply(
        self,
        event: dict[str, Any],
        levels: Iterable[dict[str, Any]] = (),
    ) -> dict[str, Any] | None:
        event_type = str(event.get("event_type") or "")
        asset_id = str(event.get("asset_id") or "")
        if not asset_id:
            return None
        book = self._books.setdefault(asset_id, _AssetBook())
        order_key = _event_order_key(event)

        if (
            event_type in _MUTATING_EVENTS
            and order_key is not None
            and book.last_order_key is not None
            and order_key <= book.last_order_key
        ):
            self._invalidate(book, "nonmonotonic_event_order")
            return self._state_row(event, book)

        if event_type == "book":
            self._apply_snapshot(book, event, levels)
        elif event_type == "price_change":
            self._apply_price_change(book, event, levels)
        elif event_type == "rest_reconciliation_book":
            self._apply_rest_reconciliation(book, event)
        else:
            return None

        if event_type in _MUTATING_EVENTS and order_key is not None:
            book.last_order_key = order_key
        return self._state_row(event, book)

    def invalidate(
        self,
        *,
        asset_ids: Iterable[str] | None,
        reason: str,
        connection_id: str | None,
        received_at_ns: int,
        received_monotonic_ns: int,
        clock_boot_id: str | None,
    ) -> list[dict[str, Any]]:
        targets = (
            sorted(self._books)
            if asset_ids is None
            else sorted({str(asset_id) for asset_id in asset_ids if str(asset_id)})
        )
        rows: list[dict[str, Any]] = []
        for asset_id in targets:
            book = self._books.setdefault(asset_id, _AssetBook())
            self._invalidate(book, reason)
            book.last_order_key = None
            rows.append(
                self._state_row(
                    {
                        "event_id": None,
                        "connection_id": connection_id,
                        "event_type": "quality_invalidation",
                        "market_id": book.market_id,
                        "asset_id": asset_id,
                        "received_at_ns": received_at_ns,
                        "received_monotonic_ns": received_monotonic_ns,
                        "clock_boot_id": clock_boot_id,
                        "exchange_timestamp_ns": None,
                        "book_hash": book.book_hash,
                    },
                    book,
                )
            )
        return rows

    def _apply_snapshot(
        self,
        book: _AssetBook,
        event: dict[str, Any],
        levels: Iterable[dict[str, Any]],
    ) -> None:
        bids, asks, error = _absolute_levels(levels)
        if error:
            self._invalidate(book, error)
            return
        book.market_id = str(event.get("market_id") or book.market_id)
        book.bids = bids
        book.asks = asks
        book.book_hash = _string_or_none(event.get("book_hash"))
        book.segment_id = f"S_{uuid.uuid4().hex}"
        book.valid = True
        book.quality_reason = "ok"
        self._validate_quotes(book, event)

    def _apply_price_change(
        self,
        book: _AssetBook,
        event: dict[str, Any],
        levels: Iterable[dict[str, Any]],
    ) -> None:
        if not book.valid:
            book.quality_reason = "awaiting_ws_snapshot"
            return
        changes = list(levels)
        if len(changes) != 1:
            self._invalidate(book, "invalid_price_change_level_count")
            return
        change = changes[0]
        side = str(change.get("side") or "").upper()
        price = _float_or_none(change.get("price"))
        size = _float_or_none(change.get("size"))
        if side not in {"BID", "ASK"} or price is None or size is None:
            self._invalidate(book, "invalid_price_change")
            return
        if not 0 < price < 1 or size < 0:
            self._invalidate(book, "invalid_price_or_size")
            return
        target = book.bids if side == "BID" else book.asks
        if size == 0:
            target.pop(price, None)
        else:
            target[price] = size
        book.market_id = str(event.get("market_id") or book.market_id)
        book.book_hash = _string_or_none(event.get("book_hash")) or book.book_hash
        self._validate_quotes(book, event)

    def _apply_rest_reconciliation(
        self,
        book: _AssetBook,
        event: dict[str, Any],
    ) -> None:
        rest_hash = _string_or_none(event.get("book_hash"))
        if not book.valid:
            book.quality_reason = "awaiting_ws_snapshot"
            return
        if not rest_hash or not book.book_hash:
            self._invalidate(book, "missing_reconciliation_hash")
            return
        if rest_hash != book.book_hash:
            self._invalidate(book, "rest_hash_mismatch")

    def _validate_quotes(self, book: _AssetBook, event: dict[str, Any]) -> None:
        best_bid = max(book.bids) if book.bids else None
        best_ask = min(book.asks) if book.asks else None
        if best_bid is not None and best_ask is not None and best_bid >= best_ask:
            self._invalidate(book, "crossed_or_locked_book")
            return
        advertised_bid = _float_or_none(event.get("best_bid"))
        advertised_ask = _float_or_none(event.get("best_ask"))
        if advertised_bid is not None and not _same_advertised_quote(
            advertised_bid, best_bid, empty_sentinel=0.0
        ):
            self._invalidate(book, "best_bid_mismatch")
            return
        if advertised_ask is not None and not _same_advertised_quote(
            advertised_ask, best_ask, empty_sentinel=1.0
        ):
            self._invalidate(book, "best_ask_mismatch")

    @staticmethod
    def _invalidate(book: _AssetBook, reason: str) -> None:
        book.valid = False
        book.quality_reason = reason

    @staticmethod
    def _state_row(event: dict[str, Any], book: _AssetBook) -> dict[str, Any]:
        bids = _sorted_levels(book.bids, reverse=True)
        asks = _sorted_levels(book.asks, reverse=False)
        best_bid = bids[0]["price"] if bids else None
        best_ask = asks[0]["price"] if asks else None
        row = {
            "reconstruction_version": BOOK_RECONSTRUCTION_VERSION,
            "source_event_id": event.get("event_id"),
            "source_message_index": event.get("message_index"),
            "connection_id": event.get("connection_id"),
            "source_event_type": event.get("event_type"),
            "market_id": event.get("market_id") or book.market_id,
            "asset_id": event.get("asset_id"),
            "received_at_ns": event.get("received_at_ns"),
            "received_monotonic_ns": event.get("received_monotonic_ns"),
            "clock_boot_id": event.get("clock_boot_id"),
            "exchange_timestamp_ns": event.get("exchange_timestamp_ns"),
            "segment_id": book.segment_id or None,
            "is_valid": book.valid,
            "quality_reason": book.quality_reason,
            "book_hash": book.book_hash,
            "best_bid": best_bid,
            "best_ask": best_ask,
            "spread": (
                best_ask - best_bid
                if best_bid is not None and best_ask is not None
                else None
            ),
            "bid_level_count": len(bids),
            "ask_level_count": len(asks),
            "best_bid_size": bids[0]["size"] if bids else None,
            "best_ask_size": asks[0]["size"] if asks else None,
            "bids_json": json.dumps(bids, separators=(",", ":"), sort_keys=True),
            "asks_json": json.dumps(asks, separators=(",", ":"), sort_keys=True),
        }
        return {column: row.get(column) for column in RECONSTRUCTED_BOOK_COLUMNS}


def _absolute_levels(
    levels: Iterable[dict[str, Any]],
) -> tuple[dict[float, float], dict[float, float], str | None]:
    bids: dict[float, float] = {}
    asks: dict[float, float] = {}
    for level in levels:
        side = str(level.get("side") or "").upper()
        price = _float_or_none(level.get("price"))
        size = _float_or_none(level.get("size"))
        if side not in {"BID", "ASK"} or price is None or size is None:
            return {}, {}, "invalid_snapshot_level"
        if not 0 < price < 1 or size < 0:
            return {}, {}, "invalid_price_or_size"
        if size == 0:
            continue
        target = bids if side == "BID" else asks
        if price in target:
            return {}, {}, "duplicate_snapshot_level"
        target[price] = size
    return bids, asks, None


def _sorted_levels(levels: dict[float, float], *, reverse: bool) -> list[dict[str, float]]:
    return [
        {"price": price, "size": levels[price]}
        for price in sorted(levels, reverse=reverse)
    ]


def _same_price(left: float, right: float | None, tolerance: float = 1e-9) -> bool:
    return right is not None and abs(left - right) <= tolerance


def _same_advertised_quote(
    advertised: float,
    reconstructed: float | None,
    *,
    empty_sentinel: float,
) -> bool:
    if reconstructed is None:
        return _same_price(advertised, empty_sentinel)
    return _same_price(advertised, reconstructed)


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _event_order_key(event: dict[str, Any]) -> tuple[int, int] | None:
    observed_ns = _int_or_none(event.get("received_monotonic_ns"))
    if observed_ns is None:
        return None
    message_index = _int_or_none(event.get("message_index"))
    if message_index is None:
        message_index = -1
    return observed_ns, message_index


def _float_or_none(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _string_or_none(value: Any) -> str | None:
    return str(value) if value not in (None, "") else None
