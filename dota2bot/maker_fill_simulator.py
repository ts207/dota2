"""Queue-aware passive-order fill simulation over valid reconstructed books."""

from __future__ import annotations

import argparse
import bisect
import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

from .execution_costs import (
    FEE_MODEL_VERSION,
    MarketExecutionParameters,
    maker_fee_usdc,
    validate_order_constraints,
)


MAKER_FILL_SIMULATOR_VERSION = "maker_queue_fill_v2"
SCENARIOS = ("pessimistic", "base", "optimistic")
DEFAULT_MARKOUT_HORIZONS_MS = (1000, 5000, 30000)


@dataclass(frozen=True)
class MakerOrder:
    asset_id: str
    side: str
    price: float
    size: float
    submitted_monotonic_ns: int
    clock_boot_id: str
    submit_latency_ms: int = 100
    max_rest_ms: int = 30000
    cancel_requested_monotonic_ns: int | None = None
    cancel_latency_ms: int = 100
    order_id: str | None = None

    def normalized(self) -> "MakerOrder":
        side = self.side.upper()
        if side not in {"BUY", "SELL"}:
            raise ValueError("maker order side must be BUY or SELL")
        if not self.asset_id or not self.clock_boot_id:
            raise ValueError("asset_id and clock_boot_id are required")
        if self.submit_latency_ms < 0 or self.cancel_latency_ms < 0:
            raise ValueError("order latencies cannot be negative")
        if self.max_rest_ms <= 0:
            raise ValueError("max_rest_ms must be positive")
        if (
            self.cancel_requested_monotonic_ns is not None
            and self.cancel_requested_monotonic_ns < self.submitted_monotonic_ns
        ):
            raise ValueError("cancel request cannot precede order submission")
        order_id = self.order_id or hashlib.sha256(
            "|".join(
                [
                    self.asset_id,
                    side,
                    str(self.price),
                    str(self.size),
                    str(self.submitted_monotonic_ns),
                    self.clock_boot_id,
                ]
            ).encode("utf-8")
        ).hexdigest()
        return MakerOrder(
            asset_id=self.asset_id,
            side=side,
            price=float(self.price),
            size=float(self.size),
            submitted_monotonic_ns=int(self.submitted_monotonic_ns),
            clock_boot_id=self.clock_boot_id,
            submit_latency_ms=int(self.submit_latency_ms),
            max_rest_ms=int(self.max_rest_ms),
            cancel_requested_monotonic_ns=(
                int(self.cancel_requested_monotonic_ns)
                if self.cancel_requested_monotonic_ns is not None
                else None
            ),
            cancel_latency_ms=int(self.cancel_latency_ms),
            order_id=order_id,
        )


def simulate_maker_order(
    order: MakerOrder,
    reconstructed_books: pd.DataFrame,
    trade_events: pd.DataFrame,
    *,
    parameters: MarketExecutionParameters,
    optimistic_cancellation_fraction: float = 0.50,
    markout_horizons_ms: Iterable[int] = DEFAULT_MARKOUT_HORIZONS_MS,
    max_markout_state_age_ms: int = 2000,
) -> list[dict[str, Any]]:
    """Run pessimistic, base, and bounded-optimistic queue scenarios.

    Pessimistic reports a fill only when verified trade-through volume clears
    all displayed depth ahead *and* the full hypothetical order. Base permits
    partial fills from verified trade flow. Optimistic also credits observed
    level-size reductions not explained by trade flow, capped at a declared
    fraction of initial queue depth.
    """
    order = order.normalized()
    validate_order_constraints(
        price=order.price,
        size=order.size,
        parameters=parameters,
    )
    if not 0 <= optimistic_cancellation_fraction <= 1:
        raise ValueError("optimistic cancellation fraction must be in [0, 1]")
    horizons = tuple(sorted({int(value) for value in markout_horizons_ms}))
    if any(value <= 0 for value in horizons):
        raise ValueError("markout horizons must be positive")
    if max_markout_state_age_ms <= 0:
        raise ValueError("max_markout_state_age_ms must be positive")
    books = _asset_clock_rows(
        reconstructed_books,
        asset_id=order.asset_id,
        clock_boot_id=order.clock_boot_id,
        time_col="received_monotonic_ns",
        required={
            "asset_id",
            "clock_boot_id",
            "received_monotonic_ns",
            "segment_id",
            "is_valid",
            "quality_reason",
            "best_bid",
            "best_ask",
            "bids_json",
            "asks_json",
        },
        label="reconstructed books",
    )
    trades = _asset_clock_rows(
        trade_events,
        asset_id=order.asset_id,
        clock_boot_id=order.clock_boot_id,
        time_col="received_monotonic_ns",
        required={
            "asset_id",
            "clock_boot_id",
            "received_monotonic_ns",
            "event_type",
            "side",
            "price",
            "size",
        },
        label="trade events",
    )
    trades = _deduplicate_trades([
        row for row in trades if str(row.get("event_type")) == "last_trade_price"
    ])
    arrival_ns = order.submitted_monotonic_ns + order.submit_latency_ms * 1_000_000
    natural_end_ns = order.submitted_monotonic_ns + order.max_rest_ms * 1_000_000
    cancel_ack_ns = (
        order.cancel_requested_monotonic_ns + order.cancel_latency_ms * 1_000_000
        if order.cancel_requested_monotonic_ns is not None
        else natural_end_ns
    )
    end_ns = min(natural_end_ns, cancel_ack_ns)
    submission_state = _state_at_or_before(books, order.submitted_monotonic_ns)
    arrival_state = _state_at_or_before(books, arrival_ns)
    rejection = _arrival_rejection(
        order,
        books,
        submission_state=submission_state,
        arrival_state=arrival_state,
        arrival_ns=arrival_ns,
    )
    if rejection is not None:
        rejected_results = []
        for scenario in SCENARIOS:
            result = _result_base(
                order,
                parameters,
                scenario=scenario,
                arrival_ns=arrival_ns,
                end_ns=end_ns,
                status="rejected",
                termination_reason=rejection,
            )
            for horizon_ms in horizons:
                result[f"markout_{horizon_ms}ms"] = None
                result[f"liquidation_markout_{horizon_ms}ms"] = None
                result[f"markout_state_age_ms_{horizon_ms}ms"] = None
            rejected_results.append(result)
        return rejected_results

    assert arrival_state is not None
    segment_id = str(arrival_state["segment_id"])
    queue_ahead = _depth_at_price(arrival_state, order.side, order.price)
    timeline = _timeline(
        books,
        trades,
        start_ns=arrival_ns,
        end_ns=end_ns,
    )
    return [
        _simulate_scenario(
            order,
            parameters=parameters,
            scenario=scenario,
            arrival_state=arrival_state,
            segment_id=segment_id,
            queue_ahead=queue_ahead,
            timeline=timeline,
            all_books=books,
            arrival_ns=arrival_ns,
            end_ns=end_ns,
            optimistic_cancellation_fraction=optimistic_cancellation_fraction,
            markout_horizons_ms=horizons,
            max_markout_state_age_ms=max_markout_state_age_ms,
        )
        for scenario in SCENARIOS
    ]


def simulate_maker_orders(
    orders: pd.DataFrame,
    reconstructed_books: pd.DataFrame,
    trade_events: pd.DataFrame,
    market_metadata: pd.DataFrame,
    *,
    optimistic_cancellation_fraction: float = 0.50,
) -> pd.DataFrame:
    required_orders = {
        "asset_id",
        "side",
        "price",
        "size",
        "submitted_monotonic_ns",
        "clock_boot_id",
    }
    _require_columns(orders, required_orders, "maker orders")
    _require_columns(
        market_metadata,
        {
            "token_id",
            "condition_id",
            "minimum_tick_size",
            "minimum_order_size",
            "received_monotonic_ns",
            "clock_boot_id",
        },
        "market metadata",
    )
    metadata = market_metadata.copy()
    metadata["received_monotonic_ns"] = pd.to_numeric(
        metadata["received_monotonic_ns"], errors="coerce"
    )
    metadata = metadata[
        metadata["received_monotonic_ns"].notna()
        & metadata["clock_boot_id"].notna()
    ].copy()
    results: list[dict[str, Any]] = []
    for row in orders.to_dict(orient="records"):
        asset_id = str(row["asset_id"])
        order_clock = str(row["clock_boot_id"])
        submitted_ns = int(row["submitted_monotonic_ns"])
        as_of = metadata[
            metadata["token_id"].astype(str).eq(asset_id)
            & metadata["clock_boot_id"].astype(str).eq(order_clock)
            & (metadata["received_monotonic_ns"] <= submitted_ns)
        ].sort_values(
            ["received_monotonic_ns", "metadata_event_id"]
            if "metadata_event_id" in metadata.columns
            else ["received_monotonic_ns"],
            kind="stable",
        )
        if as_of.empty:
            raise ValueError(
                "no as-of market metadata for maker order "
                f"token={asset_id} boot={order_clock} submitted={submitted_ns}"
            )
        info = as_of.iloc[-1].to_dict()
        parameters = MarketExecutionParameters.from_market_info(info)
        order = MakerOrder(
            asset_id=asset_id,
            side=str(row["side"]),
            price=float(row["price"]),
            size=float(row["size"]),
            submitted_monotonic_ns=int(row["submitted_monotonic_ns"]),
            clock_boot_id=str(row["clock_boot_id"]),
            submit_latency_ms=_int_or_default(row.get("submit_latency_ms"), 100),
            max_rest_ms=_int_or_default(row.get("max_rest_ms"), 30000),
            cancel_requested_monotonic_ns=_int_or_none(
                row.get("cancel_requested_monotonic_ns")
            ),
            cancel_latency_ms=_int_or_default(row.get("cancel_latency_ms"), 100),
            order_id=(
                str(row["order_id"]) if row.get("order_id") not in (None, "") else None
            ),
        )
        simulated = simulate_maker_order(
                order,
                reconstructed_books,
                trade_events,
                parameters=parameters,
                optimistic_cancellation_fraction=optimistic_cancellation_fraction,
            )
        passthrough = {
            key: row.get(key)
            for key in (
                "strategy_name",
                "maker_contract_hash",
                "fair_model_hash",
                "settlement_equivalence_id",
                "settlement_rule_hash",
                "match_id",
                "current_game_number",
                "league_id",
                "series_id",
                "tournament_day",
                "fair_prob",
                "fair_prob_se",
                "fair_prob_lower",
                "conservative_edge",
                "settled_win",
            )
            if key in row
        }
        for result in simulated:
            result.update(passthrough)
            result["metadata_event_id"] = info.get("metadata_event_id")
            result["metadata_received_monotonic_ns"] = int(
                info["received_monotonic_ns"]
            )
        results.extend(simulated)
    return pd.DataFrame(results)


def summarize_maker_fills(results: pd.DataFrame) -> dict[str, Any]:
    groups: list[dict[str, Any]] = []
    if not results.empty:
        for scenario, group in results.groupby("scenario", sort=True):
            filled = pd.to_numeric(group["filled_size"], errors="coerce").fillna(0)
            groups.append(
                {
                    "scenario": scenario,
                    "orders": int(len(group)),
                    "rejected_orders": int(group["status"].eq("rejected").sum()),
                    "full_fills": int(group["status"].eq("full_fill").sum()),
                    "partial_fills": int(group["status"].eq("partial_fill").sum()),
                    "total_filled_size": float(filled.sum()),
                    "mean_fill_fraction": float(
                        pd.to_numeric(group["fill_fraction"], errors="coerce")
                        .fillna(0)
                        .mean()
                    ),
                }
            )
    return {
        "simulator_version": MAKER_FILL_SIMULATOR_VERSION,
        "order_count": int(results["order_id"].nunique()) if not results.empty else 0,
        "result_rows": int(len(results)),
        "groups": groups,
    }


def run_maker_fill_report(
    *,
    logs_root: Path,
    orders_path: Path,
    optimistic_cancellation_fraction: float = 0.50,
) -> dict[str, Any]:
    orders = _read_frame(orders_path)
    books = _read_parquet_dir(logs_root / "clob_reconstructed_books")
    events = _read_parquet_dir(logs_root / "clob_market_events")
    metadata = _read_parquet_dir(logs_root / "clob_market_metadata")
    results = simulate_maker_orders(
        orders,
        books,
        events,
        metadata,
        optimistic_cancellation_fraction=optimistic_cancellation_fraction,
    )
    return {
        "summary": summarize_maker_fills(results),
        "results": results.to_dict(orient="records"),
    }


def format_maker_fill_report(result: dict[str, Any], output_format: str) -> str:
    if output_format == "json":
        return json.dumps(result, indent=2, sort_keys=True, default=str)
    summary = result["summary"]
    lines = [
        "# Maker fill simulation",
        "",
        f"- Simulator: `{summary['simulator_version']}`",
        f"- Orders: {summary['order_count']}",
        "",
        "| Scenario | Rejected | Full | Partial | Filled size | Mean fill fraction |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for group in summary["groups"]:
        lines.append(
            "| {scenario} | {rejected_orders} | {full_fills} | {partial_fills} | "
            "{total_filled_size:.4f} | {mean_fill_fraction:.4f} |".format(**group)
        )
    return "\n".join(lines) + "\n"


def add_maker_fill_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--logs-root", default="logs")
    parser.add_argument("--orders", required=True)
    parser.add_argument(
        "--optimistic-cancellation-fraction", type=float, default=0.50
    )
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown")
    parser.add_argument("--output", default=None)


def _simulate_scenario(
    order: MakerOrder,
    *,
    parameters: MarketExecutionParameters,
    scenario: str,
    arrival_state: dict[str, Any],
    segment_id: str,
    queue_ahead: float,
    timeline: list[tuple[int, str, dict[str, Any]]],
    all_books: list[dict[str, Any]],
    arrival_ns: int,
    end_ns: int,
    optimistic_cancellation_fraction: float,
    markout_horizons_ms: tuple[int, ...],
    max_markout_state_age_ms: int,
) -> dict[str, Any]:
    queue_remaining = queue_ahead
    order_remaining = order.size
    verified_trade_volume = 0.0
    cancellation_credit = 0.0
    maximum_credit = queue_ahead * optimistic_cancellation_fraction
    previous_depth = queue_ahead
    eligible_trade_since_state = 0.0
    first_fill_ns: int | None = None
    full_fill_ns: int | None = None
    termination_reason = (
        "cancel_ack"
        if order.cancel_requested_monotonic_ns is not None
        and end_ns
        == order.cancel_requested_monotonic_ns + order.cancel_latency_ms * 1_000_000
        else "max_rest_elapsed"
    )

    for observed_ns, kind, row in timeline:
        if kind == "book":
            if not _bool_or_none(row.get("is_valid")):
                termination_reason = f"invalid_segment:{row.get('quality_reason')}"
                break
            if str(row.get("segment_id") or "") != segment_id:
                termination_reason = "segment_changed"
                break
            new_depth = _depth_at_price(row, order.side, order.price)
            gross_reduction = max(previous_depth - new_depth, 0.0)
            unexplained_reduction = max(
                gross_reduction - eligible_trade_since_state, 0.0
            )
            if scenario == "optimistic" and unexplained_reduction > 0:
                credit = min(
                    unexplained_reduction,
                    maximum_credit - cancellation_credit,
                    queue_remaining,
                )
                if credit > 0:
                    queue_remaining -= credit
                    cancellation_credit += credit
            previous_depth = new_depth
            eligible_trade_since_state = 0.0
            continue

        if not _eligible_trade(order, row):
            continue
        volume = _float_or_none(row.get("size")) or 0.0
        if volume <= 0:
            continue
        verified_trade_volume += volume
        eligible_trade_since_state += volume
        queue_consumed = min(queue_remaining, volume)
        queue_remaining -= queue_consumed
        executable_volume = volume - queue_consumed
        if executable_volume <= 0 or order_remaining <= 0:
            continue
        filled = min(order_remaining, executable_volume)
        order_remaining -= filled
        if first_fill_ns is None:
            first_fill_ns = observed_ns
        if order_remaining <= 1e-12:
            order_remaining = 0.0
            full_fill_ns = observed_ns
            termination_reason = "full_fill"
            break

    raw_filled = order.size - order_remaining
    if scenario == "pessimistic" and raw_filled < order.size - 1e-12:
        filled_size = 0.0
        first_fill_ns = None
        full_fill_ns = None
    else:
        filled_size = raw_filled
    if filled_size >= order.size - 1e-12:
        status = "full_fill"
        filled_size = order.size
    elif filled_size > 0:
        status = "partial_fill"
    else:
        status = "no_fill"
    fill_reference_ns = full_fill_ns or first_fill_ns
    result = _result_base(
        order,
        parameters,
        scenario=scenario,
        arrival_ns=arrival_ns,
        end_ns=end_ns,
        status=status,
        termination_reason=termination_reason,
    )
    result.update(
        {
            "segment_id": segment_id,
            "arrival_best_bid": _float_or_none(arrival_state.get("best_bid")),
            "arrival_best_ask": _float_or_none(arrival_state.get("best_ask")),
            "initial_queue_ahead": queue_ahead,
            "queue_ahead_remaining": queue_remaining,
            "verified_trade_through_volume": verified_trade_volume,
            "cancellation_credit": cancellation_credit,
            "filled_size": filled_size,
            "fill_fraction": filled_size / order.size,
            "first_fill_monotonic_ns": first_fill_ns,
            "full_fill_monotonic_ns": full_fill_ns,
            "entry_notional_usdc": filled_size * order.price,
            "maker_fee_usdc": (
                maker_fee_usdc(shares=filled_size, price=order.price)
                if filled_size > 0
                else 0.0
            ),
        }
    )
    for horizon_ms in markout_horizons_ms:
        markout = _markout(
            order,
            all_books,
            fill_reference_ns=fill_reference_ns,
            horizon_ms=horizon_ms,
            segment_id=segment_id,
            max_state_age_ms=max_markout_state_age_ms,
        )
        result[f"markout_{horizon_ms}ms"] = markout["mid"]
        result[f"liquidation_markout_{horizon_ms}ms"] = markout["liquidation"]
        result[f"markout_state_age_ms_{horizon_ms}ms"] = markout["state_age_ms"]
    return result


def _result_base(
    order: MakerOrder,
    parameters: MarketExecutionParameters,
    *,
    scenario: str,
    arrival_ns: int,
    end_ns: int,
    status: str,
    termination_reason: str,
) -> dict[str, Any]:
    return {
        "simulator_version": MAKER_FILL_SIMULATOR_VERSION,
        "fee_model_version": FEE_MODEL_VERSION,
        "order_id": order.order_id,
        "scenario": scenario,
        "condition_id": parameters.condition_id,
        "asset_id": order.asset_id,
        "side": order.side,
        "price": order.price,
        "order_size": order.size,
        "submitted_monotonic_ns": order.submitted_monotonic_ns,
        "arrival_monotonic_ns": arrival_ns,
        "simulation_end_monotonic_ns": end_ns,
        "clock_boot_id": order.clock_boot_id,
        "status": status,
        "termination_reason": termination_reason,
        "segment_id": None,
        "arrival_best_bid": None,
        "arrival_best_ask": None,
        "initial_queue_ahead": None,
        "queue_ahead_remaining": None,
        "verified_trade_through_volume": 0.0,
        "cancellation_credit": 0.0,
        "filled_size": 0.0,
        "fill_fraction": 0.0,
        "first_fill_monotonic_ns": None,
        "full_fill_monotonic_ns": None,
        "entry_notional_usdc": 0.0,
        "maker_fee_usdc": 0.0,
    }


def _arrival_rejection(
    order: MakerOrder,
    books: list[dict[str, Any]],
    *,
    submission_state: dict[str, Any] | None,
    arrival_state: dict[str, Any] | None,
    arrival_ns: int,
) -> str | None:
    if submission_state is None:
        return "missing_submission_book"
    if arrival_state is None:
        return "missing_arrival_book"
    if not _bool_or_none(submission_state.get("is_valid")):
        return f"invalid_submission_book:{submission_state.get('quality_reason')}"
    if not _bool_or_none(arrival_state.get("is_valid")):
        return f"invalid_arrival_book:{arrival_state.get('quality_reason')}"
    segment_id = str(submission_state.get("segment_id") or "")
    if not segment_id or str(arrival_state.get("segment_id") or "") != segment_id:
        return "segment_changed_before_arrival"
    for state in books:
        observed_ns = int(state["received_monotonic_ns"])
        if observed_ns <= order.submitted_monotonic_ns:
            continue
        if observed_ns > arrival_ns:
            break
        if (
            not _bool_or_none(state.get("is_valid"))
            or str(state.get("segment_id") or "") != segment_id
        ):
            return "invalid_path_before_arrival"
    best_bid = _float_or_none(arrival_state.get("best_bid"))
    best_ask = _float_or_none(arrival_state.get("best_ask"))
    if best_bid is None or best_ask is None:
        return "one_sided_arrival_book"
    if order.side == "BUY" and order.price >= best_ask:
        return "post_only_would_cross"
    if order.side == "SELL" and order.price <= best_bid:
        return "post_only_would_cross"
    return None


def _timeline(
    books: list[dict[str, Any]],
    trades: list[dict[str, Any]],
    *,
    start_ns: int,
    end_ns: int,
) -> list[tuple[int, str, dict[str, Any]]]:
    items = [
        (int(row["received_monotonic_ns"]), "book", row)
        for row in books
        if start_ns < int(row["received_monotonic_ns"]) <= end_ns
    ]
    items.extend(
        (int(row["received_monotonic_ns"]), "trade", row)
        for row in trades
        if start_ns < int(row["received_monotonic_ns"]) <= end_ns
    )
    return sorted(
        items,
        key=lambda item: (
            item[0],
            _sequence_index(item[2], item[1]),
            0 if item[1] == "book" else 1,
            str(item[2].get("source_event_id") or item[2].get("event_id") or ""),
        ),
    )


def _eligible_trade(order: MakerOrder, trade: dict[str, Any]) -> bool:
    price = _float_or_none(trade.get("price"))
    if price is None:
        return False
    # The public market-stream documentation does not define whether ``side``
    # names the aggressor or resting order. Price is sufficient: a trade at or
    # through our hypothetical bid consumed bid liquidity, while a trade at or
    # through our ask consumed ask liquidity.
    trade_price = _decimal_or_none(price)
    order_price = _decimal_or_none(order.price)
    if trade_price is None or order_price is None:
        return False
    if order.side == "BUY":
        return trade_price <= order_price
    return trade_price >= order_price


def _depth_at_price(state: dict[str, Any], side: str, price: float) -> float:
    key = "bids_json" if side == "BUY" else "asks_json"
    try:
        levels = json.loads(state.get(key) or "[]")
    except (TypeError, json.JSONDecodeError):
        return 0.0
    for level in levels:
        level_price = _float_or_none(level.get("price"))
        level_size = _float_or_none(level.get("size"))
        if (
            level_price is not None
            and level_size is not None
            and _decimal_or_none(level_price) == _decimal_or_none(price)
        ):
            return max(level_size, 0.0)
    return 0.0


def _markout(
    order: MakerOrder,
    books: list[dict[str, Any]],
    *,
    fill_reference_ns: int | None,
    horizon_ms: int,
    segment_id: str,
    max_state_age_ms: int,
) -> dict[str, float | None]:
    empty = {"mid": None, "liquidation": None, "state_age_ms": None}
    if fill_reference_ns is None:
        return empty
    target_ns = fill_reference_ns + horizon_ms * 1_000_000
    state = _state_at_or_before(books, target_ns)
    if (
        state is None
        or not _bool_or_none(state.get("is_valid"))
        or str(state.get("segment_id") or "") != segment_id
    ):
        return empty
    state_age_ms = (
        target_ns - int(state["received_monotonic_ns"])
    ) / 1_000_000.0
    if state_age_ms < 0 or state_age_ms > max_state_age_ms:
        return empty
    bid = _float_or_none(state.get("best_bid"))
    ask = _float_or_none(state.get("best_ask"))
    if bid is None or ask is None:
        return empty
    mid = (bid + ask) / 2.0
    return {
        "mid": mid - order.price if order.side == "BUY" else order.price - mid,
        "liquidation": (
            bid - order.price if order.side == "BUY" else order.price - ask
        ),
        "state_age_ms": state_age_ms,
    }


def _state_at_or_before(
    books: list[dict[str, Any]], target_ns: int
) -> dict[str, Any] | None:
    if not books:
        return None
    times = [int(row["received_monotonic_ns"]) for row in books]
    index = bisect.bisect_right(times, target_ns) - 1
    return books[index] if index >= 0 else None


def _asset_clock_rows(
    frame: pd.DataFrame,
    *,
    asset_id: str,
    clock_boot_id: str,
    time_col: str,
    required: set[str],
    label: str,
) -> list[dict[str, Any]]:
    _require_columns(frame, required, label)
    selected = frame[
        frame["asset_id"].astype(str).eq(asset_id)
        & frame["clock_boot_id"].astype(str).eq(clock_boot_id)
    ].copy()
    selected[time_col] = pd.to_numeric(selected[time_col], errors="coerce")
    selected = selected[selected[time_col].notna()]
    sort_columns = [time_col]
    for candidate in ("source_message_index", "message_index", "event_id"):
        if candidate in selected.columns:
            sort_columns.append(candidate)
    return selected.sort_values(sort_columns, kind="stable").to_dict(orient="records")


def _deduplicate_trades(trades: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    deduplicated: list[dict[str, Any]] = []
    for trade in trades:
        transaction_hash = trade.get("transaction_hash")
        event_id = trade.get("event_id")
        if transaction_hash not in (None, ""):
            identity = f"transaction:{transaction_hash}"
        elif event_id not in (None, ""):
            identity = f"event:{event_id}"
        else:
            identity = "fallback:" + "|".join(
                str(trade.get(column) or "")
                for column in (
                    "asset_id",
                    "clock_boot_id",
                    "received_monotonic_ns",
                    "price",
                    "size",
                    "side",
                )
            )
        if identity in seen:
            continue
        seen.add(identity)
        deduplicated.append(trade)
    return deduplicated


def _sequence_index(row: dict[str, Any], kind: str) -> int:
    key = "source_message_index" if kind == "book" else "message_index"
    parsed = _int_or_none(row.get(key))
    return parsed if parsed is not None else 2**63 - 1


def _decimal_or_none(value: Any) -> Decimal | None:
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _read_frame(path: Path) -> pd.DataFrame:
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path)
    if path.suffix.lower() in {".parquet", ".pq"}:
        return pd.read_parquet(path)
    raise ValueError("orders file must be CSV or Parquet")


def _read_parquet_dir(path: Path) -> pd.DataFrame:
    parts = sorted(path.glob("*.parquet")) if path.exists() else []
    if not parts:
        raise FileNotFoundError(f"no parquet parts found in {path}")
    return pd.concat((pd.read_parquet(part) for part in parts), ignore_index=True)


def _require_columns(frame: pd.DataFrame, required: set[str], label: str) -> None:
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"{label} missing required columns: {missing}")


def _bool_or_none(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if value in (1, "1", "true", "True", "yes", "YES"):
        return True
    if value in (0, "0", "false", "False", "no", "NO"):
        return False
    return None


def _float_or_none(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if pd.notna(parsed) else None


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value) if value is not None and pd.notna(value) else None
    except (TypeError, ValueError):
        return None


def _int_or_default(value: Any, default: int) -> int:
    parsed = _int_or_none(value)
    return default if parsed is None else parsed
