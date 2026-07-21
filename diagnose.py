import duckdb

con = duckdb.connect()

pp = "logs/paper_positions/*.parquet"
sd = "logs/paper_validation_settled_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg/latest.parquet"

# 1. Check if old positions data was lost
print("=== PAPER POSITIONS: FILE COUNT & DATE RANGE ===")
import glob
files = sorted(glob.glob("logs/paper_positions/*.parquet"))
print(f"Number of parquet files: {len(files)}")
for f in files:
    print(f"  {f}")

# 2. Check settled_win status in paper_positions
print("\n=== SETTLED STATUS IN PAPER_POSITIONS ===")
d1 = con.execute(f"""
    SELECT 
        settled_win IS NOT NULL as is_settled,
        COUNT(*) as rows,
        COUNT(DISTINCT map_exposure_id) as maps,
        MIN(entry_received_at_utc) as earliest,
        MAX(entry_received_at_utc) as latest
    FROM read_parquet('{pp}', union_by_name=true)
    GROUP BY 1
""").fetchdf()
print(d1.to_string(index=False))

# 3. Check the settled decisions pipeline
print("\n=== SETTLED DECISIONS: STATUS ===")
d2 = con.execute(f"""
    SELECT 
        COUNT(*) as total_rows,
        COUNT(DISTINCT match_id) as unique_matches,
        SUM(CASE WHEN settled_win IS NOT NULL THEN 1 ELSE 0 END) as settled_rows,
        SUM(CASE WHEN settled_win IS NULL THEN 1 ELSE 0 END) as unsettled_rows,
        SUM(CASE WHEN signal = true THEN 1 ELSE 0 END) as total_signals,
        MAX(received_at_utc) as latest_data
    FROM read_parquet('{sd}')
""").fetchdf()
print(d2.to_string(index=False))

# 4. Check by match for unsettled
print("\n=== MATCHES IN SETTLED DECISIONS (recent) ===")
d3 = con.execute(f"""
    SELECT 
        match_id,
        MAX(received_at_utc) as latest_received,
        COUNT(*) as rows,
        SUM(CASE WHEN settled_win IS NOT NULL THEN 1 ELSE 0 END) as settled,
        SUM(CASE WHEN settled_win IS NULL THEN 1 ELSE 0 END) as unsettled
    FROM read_parquet('{sd}')
    GROUP BY match_id
    ORDER BY latest_received DESC
    LIMIT 15
""").fetchdf()
print(d3.to_string(index=False))

# 5. Check which maps in paper_positions lack settlement
print("\n=== PAPER POSITIONS: UNSETTLED MAPS ===")
d4 = con.execute(f"""
    SELECT 
        map_exposure_id,
        COUNT(*) as rows,
        COUNT(DISTINCT strategy_name) as strategies,
        MIN(entry_received_at_utc) as entry_time,
        SUM(CASE WHEN settled_win IS NOT NULL THEN 1 ELSE 0 END) as settled,
        SUM(CASE WHEN settled_win IS NULL THEN 1 ELSE 0 END) as unsettled
    FROM read_parquet('{pp}', union_by_name=true)
    GROUP BY map_exposure_id
    ORDER BY entry_time
""").fetchdf()
print(d4.to_string(index=False))

# 6. Check live settlement logs
print("\n=== LIVE SETTLEMENT LOGS (latest files) ===")
import os
live_dir = "logs/live_settled"
if os.path.exists(live_dir):
    live_files = sorted(os.listdir(live_dir))[-5:]
    for f in live_files:
        fp = os.path.join(live_dir, f)
        print(f"  {f} ({os.path.getsize(fp)} bytes)")
else:
    print("  No live_settled directory found")

