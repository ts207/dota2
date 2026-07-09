import duckdb

con = duckdb.connect()

pe = "logs/paper_exit_decisions_late_mom100_neg_bid70/*.parquet"
pp = "logs/paper_positions/*.parquet"

# Check what exit decisions exist
try:
    d = con.execute(f"""
        SELECT 
            COUNT(*) as total_exit_signals,
            COUNT(DISTINCT map_exposure_id) as maps_with_exits
        FROM read_parquet('{pe}', union_by_name=true)
    """).fetchdf()
    print("=== EXIT SIGNALS ===")
    print(d.to_string(index=False))
except Exception as e:
    print(f"Error reading exit logs: {e}")

