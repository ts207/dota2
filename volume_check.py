import duckdb

con = duckdb.connect()
sd = "logs/paper_validation_settled_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg/latest.parquet"

# How many Dota matches were there total vs how many we traded?
print("=== MATCH ACTIVITY ===")
d = con.execute(f"""
    SELECT 
        match_id,
        MAX(received_at_utc) as latest,
        SUM(CASE WHEN strategy_name LIKE '%favorite_hold_v2%' AND signal = true THEN 1 ELSE 0 END) as v2_signals,
        SUM(CASE WHEN strategy_name LIKE '%winprob%gt900%' AND signal = true THEN 1 ELSE 0 END) as ai_signals,
        COUNT(*) as total_rows,
        BOOL_AND(settled_win IS NOT NULL) as fully_settled,
        SUM(CASE WHEN settled_win IS NOT NULL THEN CAST(settled_win AS INT) ELSE 0 END) as wins_any
    FROM read_parquet('{sd}')
    GROUP BY match_id
    ORDER BY latest
""").fetchdf()
print(d.to_string(index=False))

# Game time distribution of actual signals
print("\n=== GAME TIME DISTRIBUTION (Rule v2 signals) ===")
d2 = con.execute(f"""
    SELECT 
        match_id,
        ROUND(game_time_sec / 60.0, 1) as game_min,
        side,
        ask,
        ROUND(pnl_slip_2c, 2) as pnl,
        settled_win
    FROM read_parquet('{sd}')
    WHERE strategy_name LIKE '%favorite_hold_v2%' AND signal = true AND settled_win IS NOT NULL
    ORDER BY received_at_utc
""").fetchdf()
print(d2.to_string(index=False))

# Check if any live matches are being captured currently
print("\n=== LIVE LOGS FRESHNESS ===")
import os, glob
live_files = sorted(glob.glob("logs/live/*.parquet"))
if live_files:
    latest = live_files[-1]
    print(f"Latest live file: {latest} ({os.path.getsize(latest)} bytes)")
    st = os.stat(latest)
    import time
    print(f"  Modified: {time.ctime(st.st_mtime)}")
else:
    print("No live parquet files found")

# Count total live log rows
try:
    d3 = con.execute("""
        SELECT COUNT(*) as rows, COUNT(DISTINCT match_id) as matches,
               MIN(received_at_utc) as earliest, MAX(received_at_utc) as latest
        FROM read_parquet('logs/live/*.parquet', union_by_name=true)
    """).fetchdf()
    print(d3.to_string(index=False))
except Exception as e:
    print(f"Error reading live logs: {e}")

