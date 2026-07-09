import pandas as pd
from pathlib import Path
from dota2bot.active_strategy_backtest import _load_backtest_rows, EXECUTABLE_BACKTEST_PATH
from dota2bot.paper_strategy_logger import score_paper_decisions, load_paper_model_bundle
from dota2bot.decision_reports import build_paper_validation_summary, _format_paper_validation_markdown
import warnings
warnings.simplefilter(action='ignore', category=FutureWarning)

bundle = load_paper_model_bundle()
print("Loading combined dataset...")
df = _load_backtest_rows(
    executable_path=EXECUTABLE_BACKTEST_PATH,
    live_settled_path=Path("logs/live_settled_side_snapshots/latest.parquet"),
    include_live=True
)
print(f"Loaded {len(df)} rows.")

decisions = score_paper_decisions(df, bundle, eligibility_mode="historical_research")

if "settled_win" in decisions.columns:
    decisions = decisions.drop(columns=["settled_win"])

outcomes = df[["match_id", "market_id", "token_id", "received_at_ns", "settled_win"]].copy()
for col in ["match_id", "market_id", "token_id", "received_at_ns"]:
    outcomes[col] = outcomes[col].astype("string")
    decisions[col] = decisions[col].astype("string")
outcomes = outcomes.drop_duplicates(["match_id", "market_id", "token_id", "received_at_ns"], keep="first")
decisions = decisions.merge(outcomes, on=["match_id", "market_id", "token_id", "received_at_ns"], how="left")

# Add PnL columns
ask = pd.to_numeric(decisions["ask"], errors="coerce")
settled = decisions["settled_win"].map(lambda x: x if pd.notna(x) else None)
signal = decisions["signal"].fillna(False).astype(bool)
pnl_mask = signal & settled.notna()

def _pnl(ask_series, settled_series, slip):
    return pd.Series([1.0 - (p + slip) if w else -(p + slip) for p, w in zip(ask_series, settled_series)], index=ask_series.index)

decisions.loc[pnl_mask, "paper_pnl_per_share"] = _pnl(ask[pnl_mask], settled[pnl_mask], 0.0)
decisions.loc[pnl_mask, "pnl_slip_1c"] = _pnl(ask[pnl_mask], settled[pnl_mask], 0.01)
decisions.loc[pnl_mask, "pnl_slip_2c"] = _pnl(ask[pnl_mask], settled[pnl_mask], 0.02)

print("Building report...")
summary = build_paper_validation_summary(decisions)
report = _format_paper_validation_markdown(summary)
with open("combined_report.md", "w") as f:
    f.write(report)
print("Report generated to combined_report.md")
