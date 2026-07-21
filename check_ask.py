import pandas as pd
from pathlib import Path
from dota2bot.active_strategy_backtest import _load_backtest_rows, EXECUTABLE_BACKTEST_PATH, _add_map_exposure_id
from dota2bot.paper_strategy_logger import prepare_paper_feature_frame, strategy_filter_mask
from dota2bot.strategy_contract import PAPER_RULE_SPECS

df = _load_backtest_rows(
    executable_path=EXECUTABLE_BACKTEST_PATH,
    live_settled_path=Path("logs/live_settled_side_snapshots/latest.parquet"),
    include_live=True
)
featured = prepare_paper_feature_frame(df, eligibility_mode="historical_research")
featured["active_backtest_tradable"] = featured["tradable_paper"]
spec = PAPER_RULE_SPECS[1]
signal = featured[featured["active_backtest_tradable"].fillna(False).astype(bool) & strategy_filter_mask(featured, spec)].copy()
signal = _add_map_exposure_id(signal).sort_values(["map_exposure_id", "received_at_ns"])
trades = signal.drop_duplicates(["map_exposure_id"], keep="first")
settled = trades[trades["settled_win"].notna()].copy()

print(f"Total settled trades: {len(settled)}")
print(f"Trades with ask > 0: {len(settled[pd.to_numeric(settled['book_best_ask'], errors='coerce') > 0])}")
print(f"Trades with missing/zero ask: {len(settled) - len(settled[pd.to_numeric(settled['book_best_ask'], errors='coerce') > 0])}")
