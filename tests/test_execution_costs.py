from __future__ import annotations

import pytest

from dota2bot.execution_costs import (
    MarketExecutionParameters,
    estimate_taker_buy_cost,
    maker_fee_usdc,
    taker_fee_usdc,
    validate_order_constraints,
)


def _parameters() -> MarketExecutionParameters:
    return MarketExecutionParameters(
        condition_id="condition",
        minimum_tick_size=0.01,
        minimum_order_size=5,
        fee_rate=0.05,
        fee_exponent=1,
        taker_only=True,
        taker_order_delay_enabled=True,
    )


def test_sports_fee_matches_public_100_share_table_at_midpoint():
    assert taker_fee_usdc(
        shares=100,
        price=0.50,
        fee_rate=0.05,
    ) == 1.25


def test_fee_curve_is_symmetric_and_rounded_to_five_decimals():
    low = taker_fee_usdc(shares=100, price=0.30, fee_rate=0.05)
    high = taker_fee_usdc(shares=100, price=0.70, fee_rate=0.05)

    assert low == high == 1.05


def test_makers_have_zero_protocol_fee():
    assert maker_fee_usdc(shares=100, price=0.50) == 0.0


def test_market_info_conversion_fails_closed_when_constraints_are_missing():
    with pytest.raises(ValueError, match="minimum_order_size"):
        MarketExecutionParameters.from_market_info(
            {
                "condition_id": "condition",
                "minimum_tick_size": 0.01,
            }
        )


def test_order_constraints_enforce_tick_and_minimum_size():
    validate_order_constraints(price=0.55, size=5, parameters=_parameters())

    with pytest.raises(ValueError, match="below market minimum"):
        validate_order_constraints(price=0.55, size=4.99, parameters=_parameters())
    with pytest.raises(ValueError, match="does not conform"):
        validate_order_constraints(price=0.555, size=5, parameters=_parameters())


def test_taker_cost_includes_dynamic_fee_spread_stress_and_delay_flag():
    result = estimate_taker_buy_cost(
        shares=10,
        best_bid=0.53,
        best_ask=0.55,
        parameters=_parameters(),
        stress_slippage=0.01,
    )

    assert result["taker_fee_usdc"] == 0.12375
    assert result["half_spread_cost_usdc"] == pytest.approx(0.1)
    assert result["stress_slippage_usdc"] == pytest.approx(0.1)
    assert result["total_execution_cost_usdc"] == pytest.approx(0.32375)
    assert result["taker_order_delay_enabled"] is True
