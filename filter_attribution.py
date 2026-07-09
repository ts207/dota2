import duckdb

con = duckdb.connect()
settled = "logs/paper_validation_settled_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg/latest.parquet"

# 1. Confirm the 820 is from ALL strategies, not just Primary AI
print("=== EDGE 5-8% BUCKET: WHICH STRATEGIES? ===")
d1 = con.execute(f"""
    SELECT 
        strategy_name,
        COUNT(*) as signals_in_5_8_pct_edge
    FROM read_parquet('{settled}')
    WHERE CAST(edge AS DOUBLE) >= 0.05 AND CAST(edge AS DOUBLE) < 0.08
        AND signal = true AND settled_win IS NOT NULL
    GROUP BY strategy_name
    ORDER BY signals_in_5_8_pct_edge DESC
""").fetchdf()
print(d1.to_string(index=False))

# 2. Primary AI only: full edge distribution of its 85 signals
print("\n=== PRIMARY AI ONLY: EDGE DISTRIBUTION (85 signals) ===")
d2 = con.execute(f"""
    SELECT 
        CASE
            WHEN CAST(edge AS DOUBLE) < 0.05 THEN '<5%'
            WHEN CAST(edge AS DOUBLE) < 0.08 THEN '5-8%'
            WHEN CAST(edge AS DOUBLE) < 0.10 THEN '8-10%'
            WHEN CAST(edge AS DOUBLE) < 0.15 THEN '10-15%'
            WHEN CAST(edge AS DOUBLE) < 0.20 THEN '15-20%'
            ELSE '20%+'
        END as edge_bucket,
        COUNT(*) as signals,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(SUM(pnl_slip_2c), 2) as pnl_2c
    FROM read_parquet('{settled}')
    WHERE strategy_name LIKE '%winprob%' AND signal = true AND settled_win IS NOT NULL
    GROUP BY 1
    ORDER BY MIN(CAST(edge AS DOUBLE))
""").fetchdf()
print(d2.to_string(index=False))

