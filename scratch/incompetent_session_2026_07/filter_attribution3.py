import duckdb

con = duckdb.connect()
settled = "logs/paper_validation_settled_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg/latest.parquet"

# The pnl_2c is 29.04 for both variants - that's suspicious. It means the PnL
# column was only computed for the original signal=true rows. Need to recompute.

# Simulate PnL properly for the what-if scenarios
print("=== WHAT-IF: game_time >= 600s (PnL recomputed) ===")
d1 = con.execute(f"""
    SELECT 
        'gt900_current' as variant,
        COUNT(*) as signals,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(AVG(CAST(ask AS DOUBLE)), 4) as avg_ask,
        ROUND(SUM(
            CASE WHEN CAST(settled_win AS INT) = 1 
                 THEN 1.0 - (CAST(ask AS DOUBLE) + 0.02)
                 ELSE -(CAST(ask AS DOUBLE) + 0.02)
            END
        ), 2) as pnl_2c_recomputed,
        COUNT(DISTINCT match_id) as unique_matches
    FROM read_parquet('{settled}')
    WHERE strategy_name LIKE '%winprob%' AND signal = true AND settled_win IS NOT NULL
    
    UNION ALL
    
    SELECT 
        'gt600_simulated' as variant,
        COUNT(*) as signals,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(AVG(CAST(ask AS DOUBLE)), 4) as avg_ask,
        ROUND(SUM(
            CASE WHEN CAST(settled_win AS INT) = 1 
                 THEN 1.0 - (CAST(ask AS DOUBLE) + 0.02)
                 ELSE -(CAST(ask AS DOUBLE) + 0.02)
            END
        ), 2) as pnl_2c_recomputed,
        COUNT(DISTINCT match_id) as unique_matches
    FROM read_parquet('{settled}')
    WHERE strategy_name LIKE '%winprob%' AND settled_win IS NOT NULL
        AND CAST(ask AS DOUBLE) >= 0.20 AND CAST(ask AS DOUBLE) <= 0.50
        AND CAST(edge AS DOUBLE) >= 0.05
        AND (CAST(side_mom_100 AS DOUBLE) >= 0.0 OR side_mom_100 IS NULL)
        AND CAST(game_time_sec AS DOUBLE) >= 600
    
    UNION ALL
    
    SELECT 
        'gt300_simulated' as variant,
        COUNT(*) as signals,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(AVG(CAST(ask AS DOUBLE)), 4) as avg_ask,
        ROUND(SUM(
            CASE WHEN CAST(settled_win AS INT) = 1 
                 THEN 1.0 - (CAST(ask AS DOUBLE) + 0.02)
                 ELSE -(CAST(ask AS DOUBLE) + 0.02)
            END
        ), 2) as pnl_2c_recomputed,
        COUNT(DISTINCT match_id) as unique_matches
    FROM read_parquet('{settled}')
    WHERE strategy_name LIKE '%winprob%' AND settled_win IS NOT NULL
        AND CAST(ask AS DOUBLE) >= 0.20 AND CAST(ask AS DOUBLE) <= 0.50
        AND CAST(edge AS DOUBLE) >= 0.05
        AND (CAST(side_mom_100 AS DOUBLE) >= 0.0 OR side_mom_100 IS NULL)
        AND CAST(game_time_sec AS DOUBLE) >= 300
""").fetchdf()
print(d1.to_string(index=False))

# What-if: no mom_100 filter (PnL recomputed)
print("\n=== WHAT-IF: no mom_100 filter (PnL recomputed) ===")
d2 = con.execute(f"""
    SELECT 
        'current' as variant,
        COUNT(*) as signals,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(AVG(CAST(ask AS DOUBLE)), 4) as avg_ask,
        ROUND(SUM(
            CASE WHEN CAST(settled_win AS INT) = 1 
                 THEN 1.0 - (CAST(ask AS DOUBLE) + 0.02)
                 ELSE -(CAST(ask AS DOUBLE) + 0.02)
            END
        ), 2) as pnl_2c,
        COUNT(DISTINCT match_id) as unique_matches
    FROM read_parquet('{settled}')
    WHERE strategy_name LIKE '%winprob%' AND signal = true AND settled_win IS NOT NULL
    
    UNION ALL
    
    SELECT 
        'no_mom100' as variant,
        COUNT(*) as signals,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(AVG(CAST(ask AS DOUBLE)), 4) as avg_ask,
        ROUND(SUM(
            CASE WHEN CAST(settled_win AS INT) = 1 
                 THEN 1.0 - (CAST(ask AS DOUBLE) + 0.02)
                 ELSE -(CAST(ask AS DOUBLE) + 0.02)
            END
        ), 2) as pnl_2c,
        COUNT(DISTINCT match_id) as unique_matches
    FROM read_parquet('{settled}')
    WHERE strategy_name LIKE '%winprob%' AND settled_win IS NOT NULL
        AND CAST(ask AS DOUBLE) >= 0.20 AND CAST(ask AS DOUBLE) <= 0.50
        AND CAST(edge AS DOUBLE) >= 0.05
        AND CAST(game_time_sec AS DOUBLE) >= 900
""").fetchdf()
print(d2.to_string(index=False))

# Break down the "not_research_tradable" filter (biggest killer at 27,305 rows)
print("\n=== WHAT IS 'not_research_tradable'? ===")
d3 = con.execute(f"""
    SELECT 
        reason,
        ROUND(AVG(CAST(ask AS DOUBLE)), 4) as avg_ask,
        ROUND(AVG(CAST(game_time_sec AS DOUBLE) / 60.0), 1) as avg_entry_min,
        ROUND(AVG(CAST(edge AS DOUBLE)), 4) as avg_edge,
        COUNT(*) as rows
    FROM read_parquet('{settled}')
    WHERE strategy_name LIKE '%winprob%' AND reason = 'not_research_tradable'
    LIMIT 1
""").fetchdf()
print(d3.to_string(index=False))

# Check what ask range + game time those 27k rows have
d4 = con.execute(f"""
    SELECT 
        CASE
            WHEN CAST(ask AS DOUBLE) < 0.20 THEN 'ask<0.20'
            WHEN CAST(ask AS DOUBLE) > 0.50 THEN 'ask>0.50'
            ELSE 'ask_in_range'
        END as ask_filter,
        CASE
            WHEN CAST(game_time_sec AS DOUBLE) < 900 THEN 'gt<900s'
            ELSE 'gt>=900s'
        END as time_filter,
        COUNT(*) as rows
    FROM read_parquet('{settled}')
    WHERE strategy_name LIKE '%winprob%' AND reason = 'not_research_tradable'
    GROUP BY 1, 2
    ORDER BY rows DESC
""").fetchdf()
print(d4.to_string(index=False))

