import duckdb
import pandas as pd

con = duckdb.connect()

pp = "logs/paper_positions/*.parquet"
sd = "logs/paper_validation_settled_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg/latest.parquet"

print("=== RECENT DATA COVERAGE ===")
try:
    d_dates = con.execute(f"""
        SELECT 
            CAST(received_at_utc AS DATE) as date,
            COUNT(DISTINCT match_id) as matches,
            COUNT(*) as signals
        FROM read_parquet('{sd}')
        GROUP BY 1
        ORDER BY 1 DESC
        LIMIT 5
    """).fetchdf()
    print("Settled Decisions (Last 5 Active Days):")
    print(d_dates.to_string(index=False))
except Exception as e:
    print(f"Error querying dates: {e}")

print("\n=== LATEST POSITIONS (Active Portfolio) ===")
try:
    d_pos = con.execute(f"""
        SELECT 
            map_exposure_id,
            strategy_name,
            entry_received_at_utc as entry_time,
            ROUND(entry_ask, 2) as ask,
            ROUND(edge, 3) as edge,
            shares,
            blocked_reason,
            settled_win,
            ROUND(position_pnl_2c, 2) as pnl
        FROM read_parquet('{pp}', union_by_name=true)
        WHERE shares > 0 AND blocked_reason IS NULL
        ORDER BY entry_received_at_utc DESC
        LIMIT 15
    """).fetchdf()
    print(d_pos.to_string(index=False))
except Exception as e:
    print(f"Error querying positions: {e}")

print("\n=== SHADOW STRATEGIES PERFORMANCE ===")
try:
    d_shadow = con.execute(f"""
        SELECT 
            strategy_name,
            COUNT(*) as total_signals,
            SUM(CASE WHEN shares > 0 AND blocked_reason IS NULL THEN 1 ELSE 0 END) as allowed_positions,
            COUNT(DISTINCT map_exposure_id) as maps,
            ROUND(AVG(CAST(settled_win AS INT)), 3) as win_rate,
            ROUND(SUM(CASE WHEN shares > 0 AND blocked_reason IS NULL THEN position_pnl_2c ELSE 0 END), 2) as pnl
        FROM read_parquet('{pp}', union_by_name=true)
        WHERE strategy_name LIKE '%shadow%' OR strategy_name LIKE '%tiered%'
        GROUP BY 1
        ORDER BY pnl DESC
    """).fetchdf()
    print(d_shadow.to_string(index=False))
except Exception as e:
    print(f"Error querying shadows: {e}")
    
