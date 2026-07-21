import pandas as pd
from pathlib import Path
from dota2bot.active_strategy_backtest import _load_backtest_rows, EXECUTABLE_BACKTEST_PATH, _add_map_exposure_id, _mean_bool
from dota2bot.paper_strategy_logger import prepare_paper_feature_frame, strategy_filter_mask, train_paper_model_bundle
from dota2bot.strategy_contract import PAPER_RULE_SPECS, ACTIVE_MARKET_ANCHOR_SPECS, BENCHMARK_MARKET_ANCHOR_SPECS

df = _load_backtest_rows(
    executable_path=EXECUTABLE_BACKTEST_PATH,
    live_settled_path=Path("logs/live_settled_side_snapshots/latest.parquet"),
    include_live=True
)

ml_specs = list(ACTIVE_MARKET_ANCHOR_SPECS) + list(BENCHMARK_MARKET_ANCHOR_SPECS)
rule_specs = list(PAPER_RULE_SPECS)
all_specs = ml_specs + rule_specs

# Train ML models and score
bundle = train_paper_model_bundle(executable_path=EXECUTABLE_BACKTEST_PATH, specs=ml_specs)
featured = prepare_paper_feature_frame(df, eligibility_mode="historical_research")
featured["active_backtest_tradable"] = featured["tradable_paper"]

# Score ML models
scored_ml = {}
for spec in ml_specs:
    model, features = bundle.models[spec.model_name]
    scored = featured.copy()
    for col in features:
        if col not in scored.columns:
            scored[col] = 0.0
    
    if hasattr(model, "predict_proba"):
        scored["fair_prob"] = model.predict_proba(scored[features])[:, 1]
    else:
        scored["fair_prob"] = model.predict(scored[features])
        
    scored["edge"] = scored["fair_prob"] - (pd.to_numeric(scored["book_best_ask"], errors="coerce") + 0.02)
    scored_ml[spec.strategy_name] = scored

results = []

for spec in all_specs:
    if spec in ml_specs:
        base_df = scored_ml[spec.strategy_name]
        mask = strategy_filter_mask(base_df, spec) & (base_df["edge"] >= spec.entry_threshold)
    else:
        base_df = featured
        mask = strategy_filter_mask(base_df, spec)
        
    signal = base_df[
        base_df["active_backtest_tradable"].fillna(False).astype(bool) & mask
    ].copy()
    
    if signal.empty:
        results.append((spec.strategy_name, 0, 0, 0, 0, 0))
        continue
        
    signal = _add_map_exposure_id(signal).sort_values(["map_exposure_id", "received_at_ns"])
    trades = signal.drop_duplicates(["map_exposure_id"], keep="first")
    settled = trades[trades["settled_win"].notna()]
    
    if settled.empty:
        results.append((spec.strategy_name, 0, 0, 0, 0, 0))
        continue
        
    matches = settled["match_id"].nunique()
    trades_count = len(settled)
    win_rate = _mean_bool(settled, "settled_win")
    
    total_pnl = 0.0
    for _, row in settled.iterrows():
        ask = float(row.get("book_best_ask", 0.0))
        win = bool(row.get("settled_win", False))
        c_slip = ask + 0.02
        if ask > 0:
            if win:
                total_pnl += (1.0 - c_slip)
            else:
                total_pnl -= c_slip
            
    results.append((spec.strategy_name, matches, trades_count, win_rate, total_pnl))

print(f"{'Strategy':<75} | {'Matches':<7} | {'Trades':<6} | {'Win Rate':<8} | {'1-Share PnL'}")
print("-" * 115)
for res in results:
    if len(res) == 6:
        print(f"{res[0]:<75} | {res[1]:<7} | {res[2]:<6} | 0.0%     | $0.00")
    else:
        print(f"{res[0]:<75} | {res[1]:<7} | {res[2]:<6} | {res[3]*100:>5.1f}%   | ${res[4]:>6.2f}")
