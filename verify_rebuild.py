import duckdb

con = duckdb.connect()
pp = "logs/paper_positions/*.parquet"

# Verify the rebuild
d = con.execute(f"""
    SELECT 
        settled_win IS NOT NULL as is_settled,
        COUNT(*) as rows,
        COUNT(DISTINCT map_exposure_id) as maps,
        SUM(CASE WHEN blocked_reason IS NULL AND shares > 0 THEN 1 ELSE 0 END) as allowed
    FROM read_parquet('{pp}', union_by_name=true)
    GROUP BY 1
""").fetchdf()
print("=== SETTLEMENT STATUS ===")
print(d.to_string(index=False))

# Quick PnL check for active portfolio
d2 = con.execute(f"""
    SELECT 
        COUNT(*) as positions,
        COUNT(DISTINCT map_exposure_id) as maps,
        ROUND(SUM(notional), 2) as stake,
        ROUND(SUM(position_pnl_2c), 2) as pnl,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 3) as win_rate
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
        AND (strategy_name LIKE '%winprob%gt900%' OR strategy_name LIKE '%favorite_hold_v2%')
""").fetchdf()
print("\n=== ACTIVE PORTFOLIO (AI + Rule v2) ===")
print(d2.to_string(index=False))

