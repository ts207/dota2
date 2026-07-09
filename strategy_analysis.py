import duckdb

con = duckdb.connect()
settled = "logs/paper_validation_settled_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg/latest.parquet"

# 1. Strategy overview
print("=== STRATEGY OVERVIEW ===")
df = con.execute(f"""
    SELECT 
        strategy_name,
        candidate_group,
        model_name,
        COUNT(*) as total_decisions,
        SUM(CASE WHEN signal THEN 1 ELSE 0 END) as trades,
        SUM(CASE WHEN signal AND settled_win IS NOT NULL THEN 1 ELSE 0 END) as settled_trades,
        ROUND(AVG(CASE WHEN signal AND settled_win IS NOT NULL THEN CAST(settled_win AS DOUBLE) END), 4) as win_rate,
        ROUND(AVG(CASE WHEN signal THEN CAST(ask AS DOUBLE) END), 4) as avg_ask,
        ROUND(SUM(paper_pnl_per_share), 2) as raw_pnl,
        ROUND(SUM(pnl_slip_1c), 2) as pnl_1c,
        ROUND(SUM(pnl_slip_2c), 2) as pnl_2c,
        ROUND(AVG(CASE WHEN signal THEN CAST(edge AS DOUBLE) END), 4) as avg_edge,
        ROUND(AVG(CASE WHEN signal THEN CAST(score AS DOUBLE) END), 4) as avg_score
    FROM read_parquet('{settled}')
    GROUP BY strategy_name, candidate_group, model_name
    ORDER BY SUM(pnl_slip_2c) DESC
""").fetchdf()
print(df.to_string(index=False))

# 2. Ask price distribution for trades
print("\n=== ASK PRICE DISTRIBUTION (trades only) ===")
df2 = con.execute(f"""
    SELECT 
        strategy_name,
        CASE 
            WHEN CAST(ask AS DOUBLE) < 0.20 THEN '<0.20'
            WHEN CAST(ask AS DOUBLE) < 0.30 THEN '0.20-0.30'
            WHEN CAST(ask AS DOUBLE) < 0.40 THEN '0.30-0.40'
            WHEN CAST(ask AS DOUBLE) < 0.50 THEN '0.40-0.50'
            WHEN CAST(ask AS DOUBLE) < 0.60 THEN '0.50-0.60'
            WHEN CAST(ask AS DOUBLE) < 0.70 THEN '0.60-0.70'
            WHEN CAST(ask AS DOUBLE) < 0.80 THEN '0.70-0.80'
            ELSE '0.80+'
        END as ask_bucket,
        COUNT(*) as trades,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(SUM(pnl_slip_2c), 2) as pnl_2c
    FROM read_parquet('{settled}')
    WHERE signal = true AND settled_win IS NOT NULL
    GROUP BY strategy_name, ask_bucket
    ORDER BY strategy_name, ask_bucket
""").fetchdf()
print(df2.to_string(index=False))

# 3. Game time performance
print("\n=== GAME TIME PERFORMANCE (all strategies combined) ===")
df3 = con.execute(f"""
    SELECT 
        CAST(CAST(game_time_sec AS DOUBLE) / 300 AS INT) * 5 as minute_bucket,
        COUNT(*) as trades,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(SUM(pnl_slip_2c), 2) as pnl_2c,
        ROUND(AVG(CAST(ask AS DOUBLE)), 4) as avg_ask
    FROM read_parquet('{settled}')
    WHERE signal = true AND settled_win IS NOT NULL
    GROUP BY 1
    ORDER BY 1
""").fetchdf()
print(df3.to_string(index=False))

# 4. Edge calibration
print("\n=== EDGE CALIBRATION (by edge bucket) ===")
df4 = con.execute(f"""
    SELECT 
        CASE
            WHEN CAST(edge AS DOUBLE) < 0.05 THEN '<5%'
            WHEN CAST(edge AS DOUBLE) < 0.10 THEN '5-10%'
            WHEN CAST(edge AS DOUBLE) < 0.15 THEN '10-15%'
            WHEN CAST(edge AS DOUBLE) < 0.20 THEN '15-20%'
            WHEN CAST(edge AS DOUBLE) < 0.30 THEN '20-30%'
            ELSE '30%+'
        END as edge_bucket,
        COUNT(*) as trades,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(AVG(CAST(edge AS DOUBLE)), 4) as avg_edge,
        ROUND(SUM(pnl_slip_2c), 2) as pnl_2c,
        ROUND(AVG(pnl_slip_2c), 4) as avg_pnl_per_trade
    FROM read_parquet('{settled}')
    WHERE signal = true AND settled_win IS NOT NULL AND edge IS NOT NULL
    GROUP BY 1
    ORDER BY avg_edge
""").fetchdf()
print(df4.to_string(index=False))

# 5. Unique matches traded
print("\n=== MATCH COVERAGE ===")
df5 = con.execute(f"""
    SELECT 
        COUNT(DISTINCT match_id) as unique_matches_traded,
        COUNT(*) as total_trades,
        ROUND(COUNT(*) * 1.0 / COUNT(DISTINCT match_id), 1) as avg_trades_per_match
    FROM read_parquet('{settled}')
    WHERE signal = true AND settled_win IS NOT NULL
""").fetchdf()
print(df5.to_string(index=False))

# 6. Per-match PnL spread
print("\n=== PER-MATCH PNL DISTRIBUTION ===")
df6 = con.execute(f"""
    SELECT 
        CASE
            WHEN match_pnl < -2 THEN 'big_loss (<-2)'
            WHEN match_pnl < -1 THEN 'loss (-2 to -1)'
            WHEN match_pnl < 0 THEN 'small_loss (-1 to 0)'
            WHEN match_pnl < 1 THEN 'small_win (0 to 1)'
            WHEN match_pnl < 2 THEN 'win (1 to 2)'
            ELSE 'big_win (>2)'
        END as pnl_bucket,
        COUNT(*) as matches,
        ROUND(SUM(match_pnl), 2) as total_pnl
    FROM (
        SELECT match_id, SUM(pnl_slip_2c) as match_pnl
        FROM read_parquet('{settled}')
        WHERE signal = true AND settled_win IS NOT NULL
        GROUP BY match_id
    )
    GROUP BY 1
    ORDER BY MIN(match_pnl)
""").fetchdf()
print(df6.to_string(index=False))

# 7. Correlation between strategies on same match
print("\n=== STRATEGY OVERLAP (how often multiple strategies fire on same match) ===")
df7 = con.execute(f"""
    SELECT 
        num_strategies,
        COUNT(*) as matches,
        ROUND(SUM(match_pnl), 2) as total_pnl,
        ROUND(AVG(match_pnl), 2) as avg_pnl_per_match
    FROM (
        SELECT match_id, 
               COUNT(DISTINCT strategy_name) as num_strategies,
               SUM(pnl_slip_2c) as match_pnl
        FROM read_parquet('{settled}')
        WHERE signal = true AND settled_win IS NOT NULL
        GROUP BY match_id
    )
    GROUP BY 1
    ORDER BY 1
""").fetchdf()
print(df7.to_string(index=False))

# 8. Time-of-day analysis
print("\n=== TIME OF DAY ANALYSIS ===")
df8 = con.execute(f"""
    SELECT 
        EXTRACT(HOUR FROM CAST(received_at_utc AS TIMESTAMP)) as hour_utc,
        COUNT(*) as trades,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(SUM(pnl_slip_2c), 2) as pnl_2c
    FROM read_parquet('{settled}')
    WHERE signal = true AND settled_win IS NOT NULL
    GROUP BY 1
    ORDER BY 1
""").fetchdf()
print(df8.to_string(index=False))

