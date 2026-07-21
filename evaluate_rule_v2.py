import pandas as pd
from pathlib import Path
from dota2bot.active_strategy_backtest import _load_backtest_rows, EXECUTABLE_BACKTEST_PATH
from dota2bot.paper_strategy_logger import prepare_paper_feature_frame, strategy_filter_mask
from dota2bot.strategy_contract import PAPER_RULE_SPECS

df = _load_backtest_rows(
    executable_path=EXECUTABLE_BACKTEST_PATH,
    live_settled_path=Path("logs/live_settled_side_snapshots/latest.parquet"),
    include_live=True
)

featured = prepare_paper_feature_frame(df, eligibility_mode="historical_research")
featured["active_backtest_tradable"] = featured["tradable_paper"]

spec = PAPER_RULE_SPECS[1] # Rule v2
print(f"Testing {spec.model_name}")

signal = featured[
    featured["active_backtest_tradable"]
    & strategy_filter_mask(featured, spec)
].copy()

if not signal.empty:
    from dota2bot.active_strategy_backtest import _add_map_exposure_id, _mean_bool, _mean_num, _pct, _num, _signed
    signal = _add_map_exposure_id(signal)
    signal = signal.sort_values(["map_exposure_id", "received_at_ns"])
    trades = signal.drop_duplicates(["map_exposure_id"], keep="first").reset_index(drop=True)
else:
    trades = signal

settled = trades[trades["settled_win"].notna()].copy() if "settled_win" in trades.columns else trades.iloc[0:0].copy()
ask = pd.to_numeric(settled["book_best_ask"], errors="coerce") if "book_best_ask" in settled.columns else pd.Series(dtype=float)
settled_win = settled["settled_win"].fillna(False).astype(bool) if "settled_win" in settled.columns else pd.Series(dtype=bool)

pnl = pd.Series([1.0 - price if win else -price for price, win in zip(ask, settled_win)], index=settled.index)
pnl_2c = pd.Series([1.0 - (price + 0.02) if win else -(price + 0.02) for price, win in zip(ask, settled_win)], index=settled.index)

print(f"Matches: {settled['match_id'].nunique()}")
print(f"Trades: {len(trades)}")
print(f"Win Rate: {_mean_bool(settled, 'settled_win')}")
print(f"Avg Ask: {_mean_num(settled, 'book_best_ask')}")
print(f"PnL: {pnl.sum():.2f}")
print(f"PnL 2c slip: {pnl_2c.sum():.2f}")

