from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pandas.testing as pdt

from dota2bot.active_strategy_backtest import (
    _score_active_strategy_rows,
    format_active_strategy_backtest,
)
from dota2bot.paper_strategy_logger import PaperModelBundle, score_paper_decisions
from dota2bot.schemas import DECISION_COLUMNS, SIDE_SNAPSHOT_COLUMNS
from dota2bot.strategy_contract import ACTIVE_MARKET_ANCHOR_SPECS


class FixedProbModel:
    def predict_proba(self, frame: pd.DataFrame):
        return np.tile([0.25, 0.75], (len(frame), 1))


def test_format_active_strategy_backtest_is_single_strategy_summary():
    result = {
        "strategy": "winprob_logistic_evfilter",
        "entry_threshold": 0.10,
        "eligibility_mode": "live_executable",
        "input_rows": 10,
        "raw_signal_rows": 3,
        "settled_trades": 2,
        "matches": 2,
        "win_rate": 0.5,
        "avg_ask": 0.4,
        "pnl": 0.2,
        "pnl_1c": 0.18,
        "pnl_2c": 0.16,
    }

    text = format_active_strategy_backtest(result)

    assert "Active Strategy Backtest" in text
    assert "winprob_logistic_evfilter" in text
    assert "pnl 1c: +0.1800" in text


def test_format_active_strategy_threshold_sweep():
    result = {
        "strategy": "winprob_logistic_evfilter",
        "eligibility_mode": "live_executable",
        "input_rows": 10,
        "thresholds": [
            {
                "entry_threshold": 0.10,
                "settled_trades": 2,
                "matches": 2,
                "win_rate": 0.5,
                "avg_ask": 0.4,
                "pnl": 0.2,
                "pnl_1c": 0.18,
                "pnl_2c": 0.16,
            }
        ],
    }

    text = format_active_strategy_backtest(result)

    assert "Active Strategy Threshold Backtest" in text
    assert "| 0.10 | 2 | 2 | 50.0% | 0.4000 | +0.2000 | +0.1800 | +0.1600 |" in text


def test_historical_active_scoring_has_golden_production_parity():
    row = {column: None for column in SIDE_SNAPSHOT_COLUMNS}
    row.update(
        {
            "match_id": "m1",
            "market_id": "market-1",
            "market_scope": "map_winner_explicit",
            "label_market_bucket": "MAP_WINNER",
            "current_game_number": 1,
            "token_id": "token-1",
            "side": "YES",
            "side_is_radiant": True,
            "received_at_utc": "2026-07-25T00:00:00+00:00",
            "received_at_ns": 1000,
            "book_received_at_ns": 1000,
            "book_age_ms": 100,
            "book_best_bid": 0.39,
            "book_best_ask": 0.40,
            "book_ask_size": 100,
            "book_spread": 0.01,
            "executable_snapshot": True,
            "quality_reason": "ok",
            "game_time_sec": 900,
            "radiant_lead": 5000,
            "net_worth_diff": 5000,
            "radiant_score": 20,
            "dire_score": 15,
            "source_update_age_sec": 0,
        }
    )
    spec = ACTIVE_MARKET_ANCHOR_SPECS[0]
    bundle = PaperModelBundle(
        models={spec.model_name: (FixedProbModel(), ["book_best_ask"])},
        specs=[spec],
        training_cutoff="2026-07-25T00:00:00+00:00",
        score_kinds={spec.model_name: spec.score_kind},
    )
    rows = pd.DataFrame([row])

    production = score_paper_decisions(rows, bundle)
    production = production[production["strategy_name"] == spec.strategy_name]
    historical = _score_active_strategy_rows(
        rows=rows,
        executable_path=Path("unused.parquet"),
        bundle=bundle,
    )

    pdt.assert_frame_equal(
        production[DECISION_COLUMNS].reset_index(drop=True),
        historical[DECISION_COLUMNS].reset_index(drop=True),
        check_dtype=False,
    )
