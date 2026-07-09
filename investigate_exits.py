import duckdb
import pandas as pd

con = duckdb.connect()

pe = "logs/paper_exit_decisions_late_mom100_neg_bid70/*.parquet"
pp = "logs/paper_positions/*.parquet"

# 1. Check the schema of the exit decisions
print("=== EXIT LOG SCHEMA ===")
schema = con.execute(f"DESCRIBE SELECT * FROM read_parquet('{pe}', union_by_name=true)").fetchdf()
print(schema[['column_name', 'column_type']].to_string(index=False))

# 2. Join positions with exits to simulate "Hold to End" vs "Exit Early"
print("\n=== HOLD TO END vs EXIT EARLY SIMULATION ===")
d = con.execute(f"""
    WITH exits AS (
        SELECT 
            map_exposure_id,
            side,
            MIN(game_time_sec) as exit_game_time_sec,
            MIN(exit_bid) as exit_bid
        FROM read_parquet('{pe}', union_by_name=true)
        WHERE signal = true
        GROUP BY map_exposure_id, side
    ),
    positions AS (
        SELECT 
            map_exposure_id,
            strategy_name,
            side,
            entry_ask,
            game_time_sec as entry_game_time_sec,
            settled_win,
            position_pnl_2c as hold_to_end_pnl
        FROM read_parquet('{pp}', union_by_name=true)
        WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
            AND (strategy_name LIKE '%winprob%gt900%' OR strategy_name LIKE '%favorite_hold_v2%')
    )
    SELECT 
        p.map_exposure_id,
        p.side,
        p.strategy_name,
        ROUND(p.entry_game_time_sec / 60.0, 1) as entry_min,
        ROUND(e.exit_game_time_sec / 60.0, 1) as exit_min,
        ROUND(p.entry_ask, 4) as entry_ask,
        ROUND(e.exit_bid, 4) as exit_bid,
        p.settled_win,
        ROUND(p.hold_to_end_pnl, 2) as hold_to_end_pnl,
        -- Simulate early exit PnL (Bid - Ask - 2c slip)
        ROUND(e.exit_bid - p.entry_ask - 0.02, 2) as early_exit_pnl
    FROM positions p
    JOIN exits e ON p.map_exposure_id = e.map_exposure_id AND p.side = e.side
    ORDER BY p.hold_to_end_pnl
""").fetchdf()

if d.empty:
    print("No maps found where an active portfolio position also had an early exit signal.")
else:
    print(d.to_string(index=False))
    
    print("\n=== AGGREGATE SUMMARY ON MAPS WITH EXITS ===")
    print(f"Total positions with early exit signals: {len(d)}")
    print(f"Total Hold-to-End PnL: {d['hold_to_end_pnl'].sum():.2f}")
    print(f"Total Early-Exit PnL:  {d['early_exit_pnl'].sum():.2f}")
    print(f"Net Difference (Early Exit - Hold): {(d['early_exit_pnl'].sum() - d['hold_to_end_pnl'].sum()):.2f}")

