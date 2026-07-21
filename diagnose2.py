import duckdb, os

con = duckdb.connect()

# Check if there's old paper_positions data anywhere
print("=== SEARCHING FOR OLD PAPER POSITIONS DATA ===")
for root, dirs, files in os.walk("logs"):
    for f in files:
        if "paper_positions" in root and f.endswith(".parquet"):
            fp = os.path.join(root, f)
            # Check timestamp from filename
            print(f"  {fp} ({os.path.getsize(fp)} bytes, mtime={os.path.getmtime(fp):.0f})")

# Check why matches from Jul 9 are settled in settled_decisions but NOT in paper_positions
# Example: match 8888318197 is settled in settled_decisions but map 8888318197::2 shows unsettled in paper_positions
print("\n=== CROSS-CHECK: Match 8888318197 in settled_decisions ===")
sd = "logs/paper_validation_settled_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg/latest.parquet"
d1 = con.execute(f"""
    SELECT 
        match_id,
        strategy_name,
        signal,
        settled_win,
        side,
        received_at_utc,
        ask,
        edge,
        game_time_sec
    FROM read_parquet('{sd}')
    WHERE match_id = '8888318197' AND signal = true
    ORDER BY received_at_utc
    LIMIT 20
""").fetchdf()
print(d1.to_string(index=False))

# Check paper_positions for same match
pp = "logs/paper_positions/*.parquet"
print("\n=== PAPER POSITIONS for match 8888318197 ===")
d2 = con.execute(f"""
    SELECT 
        map_exposure_id,
        strategy_name,
        settled_win,
        blocked_reason,
        shares,
        entry_received_at_utc
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE map_exposure_id LIKE '8888318197%'
    ORDER BY entry_received_at_utc
    LIMIT 20
""").fetchdf()
print(d2.to_string(index=False))

# The issue might be that paper-position-log reads settled decisions
# but doesn't re-read existing positions to update settled_win
# Check if the position logger is doing an incremental append and the settled_win is from the moment of creation
print("\n=== CHECK: Does paper_positions update settled_win retroactively? ===")
# Let's see if any position file has settled_win = True
d3 = con.execute(f"""
    SELECT 
        settled_win,
        COUNT(*) as cnt
    FROM read_parquet('{pp}', union_by_name=true)
    GROUP BY settled_win
""").fetchdf()
print(d3.to_string(index=False))

# Check the recent settled match 8905035315
print("\n=== PAPER POSITIONS for match 8905035315 (partially settled) ===")
d4 = con.execute(f"""
    SELECT 
        map_exposure_id,
        strategy_name,
        settled_win,
        blocked_reason,
        shares,
        entry_received_at_utc
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE map_exposure_id LIKE '8905035315%'
    ORDER BY entry_received_at_utc
""").fetchdf()
print(d4.to_string(index=False))

