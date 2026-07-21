import pandas as pd
from pathlib import Path
from dota2bot.active_strategy_backtest import _load_backtest_rows, EXECUTABLE_BACKTEST_PATH
from dota2bot.paper_strategy_logger import prepare_paper_feature_frame, strategy_filter_mask
from dota2bot.strategy_contract import PAPER_RULE_SPECS, ACTIVE_MARKET_ANCHOR_SPECS
from dota2bot.active_strategy_backtest import _add_map_exposure_id, _score_active_strategy_rows

df = _load_backtest_rows(
    executable_path=EXECUTABLE_BACKTEST_PATH,
    live_settled_path=Path("logs/live_settled_side_snapshots/latest.parquet"),
    include_live=True
)

# AI Strategy
scored_ai = _score_active_strategy_rows(rows=df, executable_path=EXECUTABLE_BACKTEST_PATH)
ai_spec = ACTIVE_MARKET_ANCHOR_SPECS[0]
signal_ai = scored_ai[
    scored_ai["active_backtest_tradable"].fillna(False).astype(bool)
    & strategy_filter_mask(scored_ai, ai_spec)
    & (scored_ai["edge"] >= ai_spec.entry_threshold)
].copy()

if not signal_ai.empty:
    signal_ai = _add_map_exposure_id(signal_ai).sort_values(["map_exposure_id", "received_at_ns"])
    trades_ai = signal_ai.drop_duplicates(["map_exposure_id"], keep="first")
    settled_ai = trades_ai[trades_ai["settled_win"].notna()]
    
    total_ai_pnl = 0.0
    for _, row in settled_ai.iterrows():
        ask = float(row.get("book_best_ask", 0.0))
        fair_prob = float(row.get("fair_prob", 0.0))
        win = bool(row.get("settled_win", False))
        c_slip = ask + 0.02
        edge = fair_prob - c_slip
        if edge > 0 and fair_prob > 0 and ask > 0 and c_slip < 1.0:
            kelly_pct = min(max((edge / (1.0 - c_slip)) * 0.25, 0.0), 0.10)
            target_notional = 100.0 * kelly_pct
            shares = target_notional / ask
            pnl_per_share = (1.0 - c_slip) if win else -c_slip
            total_ai_pnl += shares * pnl_per_share
    print(f"AI Strategy PnL (Quarter-Kelly, $100 Bankroll): ${total_ai_pnl:.2f}")

# Rule v2 Strategy
featured = prepare_paper_feature_frame(df, eligibility_mode="historical_research")
featured["active_backtest_tradable"] = featured["tradable_paper"]
rule_spec = PAPER_RULE_SPECS[1]

signal_rule = featured[
    featured["active_backtest_tradable"]
    & strategy_filter_mask(featured, rule_spec)
].copy()

if not signal_rule.empty:
    signal_rule = _add_map_exposure_id(signal_rule).sort_values(["map_exposure_id", "received_at_ns"])
    trades_rule = signal_rule.drop_duplicates(["map_exposure_id"], keep="first")
    settled_rule = trades_rule[trades_rule["settled_win"].notna()]
    
    total_rule_pnl = 0.0
    for _, row in settled_rule.iterrows():
        ask = float(row.get("book_best_ask", 0.0))
        win = bool(row.get("settled_win", False))
        c_slip = ask + 0.02
        if ask > 0:
            target_notional = 100.0 * 0.05
            shares = target_notional / ask
            pnl_per_share = (1.0 - c_slip) if win else -c_slip
            total_rule_pnl += shares * pnl_per_share
    print(f"Rule v2 Strategy PnL (Flat 5% / $5 Notional): ${total_rule_pnl:.2f}")

