import duckdb

con = duckdb.connect()

pe = "logs/paper_exit_decisions_late_mom100_neg_bid70/*.parquet"
pp = "logs/paper_positions/*.parquet"

# Query the exit logs directly since it already contains the PnL comparison
print("=== EARLY EXITS (late_mom100_neg_bid70) ===")
d = con.execute(f"""
    WITH actual_positions AS (
        SELECT map_exposure_id, side
        FROM read_parquet('{pp}', union_by_name=true)
        WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
            AND (strategy_name LIKE '%winprob%gt900%' OR strategy_name LIKE '%favorite_hold_v2%')
    )
    SELECT 
        e.map_exposure_id,
        e.side,
        ROUND(e.entry_ask, 4) as entry_ask,
        ROUND(e.entry_game_time_sec / 60.0, 1) as entry_min,
        ROUND(e.exit_bid, 4) as exit_bid,
        ROUND(e.exit_game_time_sec / 60.0, 1) as exit_min,
        e.settled_win,
        ROUND(e.hold_pnl_2c, 2) as hold_pnl_2c,
        ROUND(e.exit_pnl_2c, 2) as exit_pnl_2c,
        ROUND(e.pnl_delta_vs_hold, 2) as pnl_saved_by_exiting
    FROM read_parquet('{pe}', union_by_name=true) e
    JOIN actual_positions a ON e.map_exposure_id = a.map_exposure_id AND e.side = a.side
    WHERE e.exit_signal = true
    ORDER BY pnl_saved_by_exiting DESC
""").fetchdf()

if d.empty:
    print("No maps found where an active portfolio position also had an early exit signal.")
else:
    print(d.to_string(index=False))
    
    print("\n=== AGGREGATE SUMMARY ===")
    print(f"Total positions with early exit signals: {len(d)}")
    print(f"Total Hold-to-End PnL for these maps: {d['hold_pnl_2c'].sum():.2f}")
    print(f"Total Early-Exit PnL for these maps:  {d['exit_pnl_2c'].sum():.2f}")
    print(f"Net Difference (Value of Exiting):    {d['pnl_saved_by_exiting'].sum():.2f}")

