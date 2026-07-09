import duckdb

con = duckdb.connect()
settled = "logs/paper_validation_settled_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg/latest.parquet"

# The Primary AI spec has these filters:
# entry_threshold=0.05, min_ask=0.20, max_ask=0.50, min_game_time_sec=900, min_side_mom_100=0.0
# score_kind=win_prob_2c

# Trace the filter funnel for the PRIMARY AI decisions only
print("=== PRIMARY AI FILTER FUNNEL ===")
d1 = con.execute(f"""
    SELECT 
        'all_decisions' as stage,
        COUNT(*) as rows,
        SUM(CASE WHEN settled_win IS NOT NULL THEN 1 ELSE 0 END) as settled
    FROM read_parquet('{settled}')
    WHERE strategy_name LIKE '%winprob%'
    
    UNION ALL
    
    SELECT 
        'signal=true' as stage,
        COUNT(*) as rows,
        SUM(CASE WHEN settled_win IS NOT NULL THEN 1 ELSE 0 END) as settled
    FROM read_parquet('{settled}')
    WHERE strategy_name LIKE '%winprob%' AND signal = true
    
    UNION ALL
    
    SELECT 
        'signal=false' as stage,
        COUNT(*) as rows,
        SUM(CASE WHEN settled_win IS NOT NULL THEN 1 ELSE 0 END) as settled
    FROM read_parquet('{settled}')
    WHERE strategy_name LIKE '%winprob%' AND (signal = false OR signal IS NULL)
""").fetchdf()
print(d1.to_string(index=False))

# Now look at the non-signal rows: what is the "reason" column?
print("\n=== PRIMARY AI: WHY SIGNAL=FALSE (reason column) ===")
d2 = con.execute(f"""
    SELECT 
        reason,
        COUNT(*) as rows
    FROM read_parquet('{settled}')
    WHERE strategy_name LIKE '%winprob%' AND (signal = false OR signal IS NULL)
    GROUP BY reason
    ORDER BY rows DESC
    LIMIT 20
""").fetchdf()
print(d2.to_string(index=False))

# Decompose: which filter killed each row?
print("\n=== PRIMARY AI: FILTER DECOMPOSITION (non-signal rows) ===")
d3 = con.execute(f"""
    SELECT 
        CASE
            WHEN CAST(game_time_sec AS DOUBLE) < 900 THEN 'game_time < 900s (15min)'
            WHEN CAST(ask AS DOUBLE) < 0.20 OR CAST(ask AS DOUBLE) > 0.50 THEN 'ask outside 0.20-0.50'
            WHEN CAST(edge AS DOUBLE) < 0.05 THEN 'edge < 5%'
            WHEN CAST(side_mom_100 AS DOUBLE) < 0.0 THEN 'side_mom_100 < 0'
            WHEN ask IS NULL THEN 'no book/ask'
            ELSE 'other/unknown'
        END as filter_reason,
        COUNT(*) as rows_killed,
        ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER(), 1) as pct
    FROM read_parquet('{settled}')
    WHERE strategy_name LIKE '%winprob%' AND (signal = false OR signal IS NULL)
    GROUP BY 1
    ORDER BY rows_killed DESC
""").fetchdf()
print(d3.to_string(index=False))

# What if we relaxed game_time to 600s (10min)?
print("\n=== WHAT-IF: game_time >= 600s instead of 900s ===")
d4 = con.execute(f"""
    SELECT 
        'gt900_current' as variant,
        COUNT(*) as signals,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(SUM(pnl_slip_2c), 2) as pnl_2c
    FROM read_parquet('{settled}')
    WHERE strategy_name LIKE '%winprob%' AND signal = true AND settled_win IS NOT NULL
    
    UNION ALL
    
    -- Simulate: what rows WOULD have been signals if game_time >= 600?
    SELECT 
        'gt600_simulated' as variant,
        COUNT(*) as signals,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(SUM(pnl_slip_2c), 2) as pnl_2c
    FROM read_parquet('{settled}')
    WHERE strategy_name LIKE '%winprob%' AND settled_win IS NOT NULL
        AND CAST(ask AS DOUBLE) >= 0.20 AND CAST(ask AS DOUBLE) <= 0.50
        AND CAST(edge AS DOUBLE) >= 0.05
        AND (CAST(side_mom_100 AS DOUBLE) >= 0.0 OR side_mom_100 IS NULL)
        AND CAST(game_time_sec AS DOUBLE) >= 600
""").fetchdf()
print(d4.to_string(index=False))

# What if we relaxed mom_100 filter?
print("\n=== WHAT-IF: no mom_100 filter ===")
d5 = con.execute(f"""
    SELECT 
        'current' as variant,
        COUNT(*) as signals,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(SUM(pnl_slip_2c), 2) as pnl_2c
    FROM read_parquet('{settled}')
    WHERE strategy_name LIKE '%winprob%' AND signal = true AND settled_win IS NOT NULL
    
    UNION ALL
    
    SELECT 
        'no_mom100_filter' as variant,
        COUNT(*) as signals,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(SUM(pnl_slip_2c), 2) as pnl_2c
    FROM read_parquet('{settled}')
    WHERE strategy_name LIKE '%winprob%' AND settled_win IS NOT NULL
        AND CAST(ask AS DOUBLE) >= 0.20 AND CAST(ask AS DOUBLE) <= 0.50
        AND CAST(edge AS DOUBLE) >= 0.05
        AND CAST(game_time_sec AS DOUBLE) >= 900
""").fetchdf()
print(d5.to_string(index=False))

