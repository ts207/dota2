from __future__ import annotations

import pandas as pd

from dota2bot.maker_promotion import (
    MakerPromotionPolicy,
    assess_maker_candidate,
)


def _positive_results() -> pd.DataFrame:
    rows = []
    for scenario in ("pessimistic", "base", "optimistic"):
        for index in range(8):
            rows.append(
                {
                    "order_id": f"o{index}",
                    "strategy_name": "stable_state_discount_maker_v1",
                    "maker_contract_hash": "a" * 64,
                    "scenario": scenario,
                    "match_id": f"m{index}",
                    "current_game_number": 1,
                    "series_id": f"s{index}",
                    "league_id": f"league-{index % 4}",
                    "side": "BUY",
                    "price": 0.50,
                    "filled_size": 5.0,
                    "settled_win": True,
                    "liquidation_markout_1000ms": 0.01,
                    "liquidation_markout_5000ms": 0.02,
                    "liquidation_markout_30000ms": 0.03,
                }
            )
    return pd.DataFrame(rows)


def test_maker_promotion_requires_both_conservative_scenarios():
    policy = MakerPromotionPolicy(
        minimum_exposure_maps=8,
        minimum_filled_maps=8,
        minimum_leagues=4,
        bootstrap_repetitions=100,
    )
    result = assess_maker_candidate(_positive_results(), policy=policy)

    assert result["promotion_ready"] is True
    assert result["execution_authorized"] is False
    assert result["maker_rebates_included"] is False
    assert all(
        row["passes_all_gates"]
        for row in result["scenarios"]
        if row["scenario"] in {"pessimistic", "base"}
    )
    optimistic = next(
        row for row in result["scenarios"] if row["scenario"] == "optimistic"
    )
    assert optimistic["passes_all_gates"] is False


def test_optimistic_only_results_cannot_promote():
    results = _positive_results()
    results = results[results["scenario"].eq("optimistic")]
    policy = MakerPromotionPolicy(
        minimum_exposure_maps=8,
        minimum_filled_maps=8,
        minimum_leagues=4,
        bootstrap_repetitions=100,
    )

    assessment = assess_maker_candidate(results, policy=policy)

    assert assessment["promotion_ready"] is False
    assert assessment["missing_promotable_scenarios"] == [
        "pessimistic",
        "base",
    ]
