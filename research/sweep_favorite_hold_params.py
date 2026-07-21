"""Systematic parameter sweep for the favorite-hold kill-momentum rule family.

The four existing variants (v1, v2, ask62_gt600_shadow, ask65_gt600_shadow,
tiered_mom_shadow) were all found to lose money after 1c/2c slippage on the
clean executable backtest dataset (see research/compare_all_strategy_specs.py).
This sweeps ask range x kill_mom threshold x game_time cutoff over the same
rule shape to check whether any point in that space clears the promotion gate,
or whether the whole family is dead on this dataset.

Uses the same tested code path as compare_all_strategy_specs.py: real book
data only, DEFAULT_ELIGIBILITY_MODE (live_executable, matching the active
strategy backtest), first-signal-per-map dedup, real 0/1c/2c settlement PnL,
97.5% one-sided Wilson lower bound matching the actual promotion gate.

Usage:
    PYTHONPATH=. .venv/bin/python research/sweep_favorite_hold_params.py
"""

from __future__ import annotations

import itertools
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from dota2bot.paper_strategy_logger import (
    DEFAULT_ELIGIBILITY_MODE,
    EXECUTABLE_BACKTEST_PATH,
    add_rule_scores,
    prepare_paper_feature_frame,
)
from dota2bot.strategy_contract import ACTIVE_MARKET_EQUIVALENT_SCOPES, StrategySpec
from research.compare_all_strategy_specs import backtest_spec

MIN_TRADES_TO_REPORT = 15
WILSON_CONFIDENCE = 0.975

ASK_RANGES = [
    (0.50, 0.65), (0.50, 0.70), (0.50, 0.75), (0.50, 0.80),
    (0.55, 0.70), (0.55, 0.75), (0.55, 0.80),
    (0.60, 0.75), (0.60, 0.80), (0.60, 0.85),
    (0.65, 0.80), (0.65, 0.85),
]
KILL_MOM_THRESHOLDS = [1.0, 2.0, 3.0]
GAME_TIME_CUTOFFS = [600, 900, 1200, 1500]


def wilson_lower_bound(wins: int, n: int, confidence: float = WILSON_CONFIDENCE) -> float | None:
    if n == 0:
        return None
    p = wins / n
    z = stats.norm.ppf(confidence)
    denom = 1 + z**2 / n
    center = p + z**2 / (2 * n)
    margin = z * np.sqrt(p * (1 - p) / n + z**2 / (4 * n**2))
    return (center - margin) / denom


def run() -> list[dict[str, Any]]:
    rows = pd.read_parquet(EXECUTABLE_BACKTEST_PATH)
    featured = prepare_paper_feature_frame(rows, eligibility_mode=DEFAULT_ELIGIBILITY_MODE)

    results = []
    for (min_ask, max_ask), kill_mom, min_gt in itertools.product(ASK_RANGES, KILL_MOM_THRESHOLDS, GAME_TIME_CUTOFFS):
        spec = StrategySpec(
            model_name="gettoplive_kill_mom_favorite_hold_rule",
            strategy_name=f"sweep_ask{min_ask:.2f}_{max_ask:.2f}_km{kill_mom:.0f}_gt{min_gt}",
            candidate_group="sweep",
            entry_threshold=1.0,
            score_kind="rule_binary",
            market_scopes=ACTIVE_MARKET_EQUIVALENT_SCOPES,
            min_ask=min_ask,
            max_ask=max_ask,
            min_side_kill_mom=kill_mom,
            min_side_mom_100=0.0,
            min_game_time_sec=min_gt,
            deterministic_rule=True,
        )
        scored = add_rule_scores(featured, spec)
        result = backtest_spec(scored, spec)
        n = result["settled_trades"]
        if n < MIN_TRADES_TO_REPORT:
            continue
        wins = round((result["win_rate"] or 0.0) * n)
        lower = wilson_lower_bound(wins, n)
        result["min_ask"] = min_ask
        result["max_ask"] = max_ask
        result["min_side_kill_mom"] = kill_mom
        result["min_game_time_sec"] = min_gt
        result["wilson_lower_975"] = lower
        result["clears_gate"] = bool(lower is not None and result["avg_ask"] is not None and lower > result["avg_ask"])
        results.append(result)
    return results


def format_table(results: list[dict[str, Any]], *, top_n: int = 20) -> str:
    ranked = sorted(results, key=lambda r: r["pnl_2c"], reverse=True)[:top_n]
    lines = [
        "| ask range | kill_mom | game_time | trades | matches | win | avg ask | wilson lower | pnl 2c | clears gate |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |",
    ]
    for r in ranked:
        lines.append(
            f"| {r['min_ask']:.2f}-{r['max_ask']:.2f} | {r['min_side_kill_mom']:.0f} | {r['min_game_time_sec']} | "
            f"{r['settled_trades']} | {r['matches']} | {r['win_rate']*100:.1f}% | {r['avg_ask']:.3f} | "
            f"{r['wilson_lower_975']:.3f} | {r['pnl_2c']:+.2f} | {'YES' if r['clears_gate'] else 'no'} |"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    results = run()
    print(f"combinations tested: {len(results)} (min {MIN_TRADES_TO_REPORT} settled trades)")
    clearing = [r for r in results if r["clears_gate"]]
    print(f"combinations clearing the Wilson-bound gate: {len(clearing)}")
    print()
    print(format_table(results))
