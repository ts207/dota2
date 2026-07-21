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

spec = PAPER_RULE_SPECS[1] # paper_gettoplive_kill_mom_favorite_hold_v2

signal = featured[
    featured["active_backtest_tradable"].fillna(False).astype(bool) & strategy_filter_mask(featured, spec)
].copy()

if not signal.empty:
    signal = _add_map_exposure_id(signal).sort_values(["map_exposure_id", "received_at_ns"])
    trades = signal.drop_duplicates(["map_exposure_id"], keep="first")
    settled = trades[trades["settled_win"].notna()].copy()
    
    # Sort by time to get the most recent trades
    settled = settled.sort_values("received_at_ns", ascending=False)
    recent = settled.head(6)
    
    print(f"Investigating the last {len(recent)} trades for Rule v2:\n")
    for _, row in recent.iterrows():
        match_id = row.get("match_id")
        game = row.get("current_game_number")
        team = row.get("team")
        ask = row.get("book_best_ask")
        game_time = row.get("game_time_sec")
        kill_mom = row.get("side_kill_mom")
        win = row.get("settled_win")
        time_received = pd.to_datetime(row.get("received_at_ns"), unit="ns")
        
        print(f"Time: {time_received}")
        print(f"Match: {match_id} (Game {game}) - Team: {team}")
        print(f"Outcome: {'WIN' if win else 'LOSS'} | Ask: {ask} | Game Time: {game_time}s | Kill Mom: {kill_mom}")
        print("-" * 50)
        
