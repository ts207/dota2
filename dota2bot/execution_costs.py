"""Market-specific CLOB V2 execution constraints and cost estimates."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Any


FEE_MODEL_VERSION = "polymarket_clob_v2_price_curve_v1"
FEE_QUANTUM = Decimal("0.00001")


@dataclass(frozen=True)
class MarketExecutionParameters:
    condition_id: str
    minimum_tick_size: float
    minimum_order_size: float
    fee_rate: float
    fee_exponent: float = 1.0
    taker_only: bool = True
    maker_base_fee_bps: float = 0.0
    taker_base_fee_bps: float = 0.0
    taker_order_delay_enabled: bool = False
    minimum_order_age_sec: float | None = None

    @classmethod
    def from_market_info(cls, info: dict[str, Any]) -> "MarketExecutionParameters":
        required = {
            "condition_id": info.get("condition_id"),
            "minimum_tick_size": info.get("minimum_tick_size"),
            "minimum_order_size": info.get("minimum_order_size"),
        }
        missing = sorted(key for key, value in required.items() if value is None or value == "")
        if missing:
            raise ValueError(f"CLOB market info missing execution parameters: {missing}")
        return cls(
            condition_id=str(info["condition_id"]),
            minimum_tick_size=float(info["minimum_tick_size"]),
            minimum_order_size=float(info["minimum_order_size"]),
            fee_rate=float(info.get("fee_rate") or 0.0),
            fee_exponent=float(info.get("fee_exponent") or 1.0),
            taker_only=bool(info.get("taker_only", True)),
            maker_base_fee_bps=float(info.get("maker_base_fee_bps") or 0.0),
            taker_base_fee_bps=float(info.get("taker_base_fee_bps") or 0.0),
            taker_order_delay_enabled=bool(info.get("taker_order_delay_enabled")),
            minimum_order_age_sec=(
                float(info["minimum_order_age_sec"])
                if info.get("minimum_order_age_sec") is not None
                else None
            ),
        )


def taker_fee_usdc(
    *,
    shares: float,
    price: float,
    fee_rate: float,
    fee_exponent: float = 1.0,
) -> float:
    """Return the protocol fee rounded to Polymarket's five-decimal precision.

    The documented V2 curve is ``shares × rate × p × (1-p)``. Market metadata
    also declares an exponent for the price component, so exponent 1 exactly
    reproduces the public tables while other configured curves apply the
    exponent to ``p × (1-p)``.
    """
    quantity = _positive_decimal(shares, "shares")
    probability = Decimal(str(price))
    rate = Decimal(str(fee_rate))
    exponent = Decimal(str(fee_exponent))
    if probability <= 0 or probability >= 1:
        raise ValueError("price must be strictly between 0 and 1")
    if rate < 0:
        raise ValueError("fee_rate cannot be negative")
    if exponent <= 0:
        raise ValueError("fee_exponent must be positive")
    price_component = probability * (Decimal("1") - probability)
    raw = quantity * rate * (price_component ** exponent)
    return float(raw.quantize(FEE_QUANTUM, rounding=ROUND_HALF_UP))


def maker_fee_usdc(*, shares: float, price: float) -> float:
    _positive_decimal(shares, "shares")
    if not 0 < price < 1:
        raise ValueError("price must be strictly between 0 and 1")
    return 0.0


def validate_order_constraints(
    *,
    price: float,
    size: float,
    parameters: MarketExecutionParameters,
    tolerance: float = 1e-9,
) -> None:
    if not 0 < price < 1:
        raise ValueError("price must be strictly between 0 and 1")
    if size < parameters.minimum_order_size:
        raise ValueError(
            f"size {size} is below market minimum {parameters.minimum_order_size}"
        )
    ticks = price / parameters.minimum_tick_size
    if abs(ticks - round(ticks)) > tolerance:
        raise ValueError(
            f"price {price} does not conform to tick size {parameters.minimum_tick_size}"
        )


def estimate_taker_buy_cost(
    *,
    shares: float,
    best_bid: float,
    best_ask: float,
    parameters: MarketExecutionParameters,
    stress_slippage: float = 0.0,
) -> dict[str, float | str | bool]:
    validate_order_constraints(
        price=best_ask,
        size=shares,
        parameters=parameters,
    )
    if best_bid > best_ask:
        raise ValueError("crossed book cannot be costed")
    fee = taker_fee_usdc(
        shares=shares,
        price=best_ask,
        fee_rate=parameters.fee_rate,
        fee_exponent=parameters.fee_exponent,
    )
    midpoint = (best_bid + best_ask) / 2.0
    half_spread = shares * max(best_ask - midpoint, 0.0)
    stress = shares * max(stress_slippage, 0.0)
    return {
        "fee_model_version": FEE_MODEL_VERSION,
        "shares": float(shares),
        "entry_price": float(best_ask),
        "taker_fee_usdc": fee,
        "half_spread_cost_usdc": half_spread,
        "stress_slippage_usdc": stress,
        "total_execution_cost_usdc": fee + half_spread + stress,
        "taker_order_delay_enabled": parameters.taker_order_delay_enabled,
    }


def _positive_decimal(value: float, label: str) -> Decimal:
    parsed = Decimal(str(value))
    if parsed <= 0:
        raise ValueError(f"{label} must be positive")
    return parsed
