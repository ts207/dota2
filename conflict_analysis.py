import duckdb
import pandas as pd

con = duckdb.connect()

pp = "logs/paper_positions/*.parquet"

# Find maps where Rule v2 and Primary AI both signaled, but on OPPOSITE sides
# To do this, we look at the raw signals before portfolio manager blocked them,
# or we look at the paper_positions ledger which records blocks.
# Actually paper_positions has all candidate entries (even blocked).
print("=== SHADOW B: AI vs RULE CONFLICT ANALYSIS ===")
query = f"""
WITH rule_signals AS (
    SELECT map_exposure_id, side, entry_ask, edge, position_pnl_2c, settled_win, shares, blocked_reason, game_time_sec
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE strategy_name = 'paper_gettoplive_kill_mom_favorite_hold_v2'
      AND blocked_reason IS NULL AND shares > 0 -- or we can just look at any signal they made
),
ai_signals AS (
    SELECT map_exposure_id, side, entry_ask, edge, position_pnl_2c, settled_win, shares, blocked_reason, game_time_sec
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE strategy_name = 'paper_winprob_logistic_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg'
      -- include blocked signals because that's what we want to analyze (AI blocked due to rule)
)
SELECT 
    r.map_exposure_id,
    r.side as rule_side,
    ROUND(r.entry_ask, 4) as rule_ask,
    ROUND(r.game_time_sec / 60.0, 1) as rule_entry_min,
    r.settled_win as rule_win,
    ROUND(r.position_pnl_2c, 2) as rule_pnl,
    a.side as ai_side,
    ROUND(a.entry_ask, 4) as ai_ask,
    ROUND(a.game_time_sec / 60.0, 1) as ai_entry_min,
    ROUND(a.edge, 4) as ai_edge,
    a.blocked_reason as ai_blocked_reason,
    ROUND(a.position_pnl_2c, 2) as ai_simulated_pnl
FROM rule_signals r
JOIN ai_signals a ON r.map_exposure_id = a.map_exposure_id
WHERE r.side != a.side
"""

df = con.execute(query).fetchdf()

if df.empty:
    print("No maps found where Rule v2 and Primary AI wanted opposite sides.")
else:
    # We need to simulate the AI PnL if it was blocked.
    # In the ledger, blocked rows might have 0 pnl. Let's calculate it manually if it's 0.
    def calc_ai_pnl(row):
        # if ai was a winner, PnL = 1 - (ask + 0.02)
        # if loser, PnL = -(ask + 0.02)
        # We can infer ai win from rule win since they are opposite sides.
        ai_win = 1 if row['rule_win'] == 0 else 0
        ai_ask = row['ai_ask']
        stake = 1.0 # assuming flat 1 unit
        if ai_win == 1:
            return stake - (ai_ask + 0.02)
        else:
            return -(ai_ask + 0.02)
            
    df['ai_simulated_pnl'] = df.apply(calc_ai_pnl, axis=1)
    print(df.to_string(index=False))
    
    print("\n=== AGGREGATE SUMMARY ===")
    print(f"Total conflicting maps: {len(df)}")
    print(f"Rule v2 total PnL: {df['rule_pnl'].sum():.2f}")
    print(f"Primary AI simulated PnL: {df['ai_simulated_pnl'].sum():.2f}")

