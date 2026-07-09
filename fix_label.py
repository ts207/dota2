import duckdb

con = duckdb.connect()
pp = "logs/paper_positions/*.parquet"

# Fix: count unique maps WHERE position was actually allowed
print("=== CORRECTED: UNIQUE MAPS WITH ALLOWED POSITIONS ===")
d = con.execute(f"""
    SELECT 
        strategy_name,
        COUNT(*) as allowed_positions,
        COUNT(DISTINCT map_exposure_id) as maps_with_allowed_positions
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE blocked_reason IS NULL AND shares > 0
    GROUP BY strategy_name
    ORDER BY allowed_positions DESC
""").fetchdf()
print(d.to_string(index=False))
