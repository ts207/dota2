import duckdb

con = duckdb.connect()

sd = "logs/paper_validation_settled_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg/latest.parquet"
pp = "logs/paper_positions/*.parquet"

###############################################################################
# APPROACH: Use settled_decisions as the source of truth for signals,
# then simulate controlled exposure (1 position per map per strategy)
# to get the real portfolio PnL.
###############################################################################

print("=" * 80)
print("FULL ANALYSIS: SETTLED DECISIONS → SIMULATED CONTROLLED PORTFOLIO")
print("=" * 80)

# First, check how many matches have full settlement
print("\n=== MATCH OVERVIEW ===")
d0 = con.execute(f"""
    SELECT 
        COUNT(DISTINCT match_id) as total_matches,
        SUM(CASE WHEN all_settled THEN 1 ELSE 0 END) as fully_settled_matches,
        SUM(CASE WHEN NOT all_settled THEN 1 ELSE 0 END) as partially_settled
    FROM (
        SELECT 
            match_id,
            BOOL_AND(settled_win IS NOT NULL) as all_settled
        FROM read_parquet('{sd}')
        GROUP BY match_id
    )
""").fetchdf()
print(d0.to_string(index=False))

# Simulate controlled portfolio by taking the FIRST signal per map per strategy
# (same logic as ExposureManager with max_entries_per_map=1)
print("\n=== SIMULATED CONTROLLED PORTFOLIO: FIRST ENTRY PER MAP PER STRATEGY ===")
d1 = con.execute(f"""
    WITH first_entry AS (
        SELECT *,
            ROW_NUMBER() OVER (
                PARTITION BY strategy_name, 
                    CONCAT(match_id, '::', COALESCE(CAST(current_game_number AS VARCHAR), 'MAPEQUIV'))
                ORDER BY received_at_ns
            ) as rn,
            CONCAT(match_id, '::', COALESCE(CAST(current_game_number AS VARCHAR), 'MAPEQUIV')) as map_id
        FROM read_parquet('{sd}')
        WHERE signal = true AND settled_win IS NOT NULL
    )
    SELECT 
        strategy_name,
        COUNT(*) as positions,
        COUNT(DISTINCT map_id) as unique_maps,
        ROUND(SUM(ask), 2) as total_stake,
        ROUND(SUM(pnl_slip_2c), 2) as pnl_2c,
        ROUND(SUM(pnl_slip_2c) / NULLIF(SUM(ask), 0) * 100, 1) as roi_pct,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        SUM(CAST(settled_win AS INT)) as wins,
        COUNT(*) - SUM(CAST(settled_win AS INT)) as losses
    FROM first_entry
    WHERE rn = 1
    GROUP BY strategy_name
    ORDER BY pnl_2c DESC
""").fetchdf()
print(d1.to_string(index=False))

# Combined AI + Rule v2 (active portfolio strategies)
print("\n=== COMBINED ACTIVE PORTFOLIO (AI gt900 + Rule v2): FIRST ENTRY PER MAP ===")
d2 = con.execute(f"""
    WITH first_entry AS (
        SELECT *,
            ROW_NUMBER() OVER (
                PARTITION BY strategy_name, 
                    CONCAT(match_id, '::', COALESCE(CAST(current_game_number AS VARCHAR), 'MAPEQUIV'))
                ORDER BY received_at_ns
            ) as rn,
            CONCAT(match_id, '::', COALESCE(CAST(current_game_number AS VARCHAR), 'MAPEQUIV')) as map_id
        FROM read_parquet('{sd}')
        WHERE signal = true AND settled_win IS NOT NULL
            AND (strategy_name LIKE '%winprob%gt900%' OR strategy_name LIKE '%favorite_hold_v2%')
    )
    SELECT 
        COUNT(*) as positions,
        COUNT(DISTINCT map_id) as unique_maps,
        SUM(CAST(settled_win AS INT)) as wins,
        COUNT(*) - SUM(CAST(settled_win AS INT)) as losses,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(SUM(ask), 2) as total_stake,
        ROUND(SUM(pnl_slip_2c), 2) as pnl_2c,
        ROUND(SUM(pnl_slip_2c) / NULLIF(SUM(ask), 0) * 100, 1) as roi_pct,
        ROUND(AVG(pnl_slip_2c), 3) as avg_pnl,
        ROUND(MIN(pnl_slip_2c), 2) as worst_trade,
        ROUND(MAX(pnl_slip_2c), 2) as best_trade
    FROM first_entry
    WHERE rn = 1
""").fetchdf()
print(d2.to_string(index=False))

# Per-map detail
print("\n=== PER-MAP PnL (AI + v2, chronological) ===")
d3 = con.execute(f"""
    WITH first_entry AS (
        SELECT *,
            ROW_NUMBER() OVER (
                PARTITION BY strategy_name, 
                    CONCAT(match_id, '::', COALESCE(CAST(current_game_number AS VARCHAR), 'MAPEQUIV'))
                ORDER BY received_at_ns
            ) as rn,
            CONCAT(match_id, '::', COALESCE(CAST(current_game_number AS VARCHAR), 'MAPEQUIV')) as map_id
        FROM read_parquet('{sd}')
        WHERE signal = true AND settled_win IS NOT NULL
            AND (strategy_name LIKE '%winprob%gt900%' OR strategy_name LIKE '%favorite_hold_v2%')
    )
    SELECT 
        map_id,
        COUNT(*) as positions,
        STRING_AGG(DISTINCT 
            CASE 
                WHEN strategy_name LIKE '%winprob%' THEN 'AI'
                ELSE 'Rule'
            END, '+') as strats,
        ROUND(SUM(ask), 2) as stake,
        ROUND(SUM(pnl_slip_2c), 2) as pnl,
        BOOL_AND(settled_win) as all_won,
        MIN(received_at_utc) as entry_time
    FROM first_entry
    WHERE rn = 1
    GROUP BY map_id
    ORDER BY entry_time
""").fetchdf()
print(d3.to_string(index=False))

# Cumulative equity curve
print("\n=== EQUITY CURVE ===")
d4 = con.execute(f"""
    WITH first_entry AS (
        SELECT *,
            ROW_NUMBER() OVER (
                PARTITION BY strategy_name, 
                    CONCAT(match_id, '::', COALESCE(CAST(current_game_number AS VARCHAR), 'MAPEQUIV'))
                ORDER BY received_at_ns
            ) as rn,
            CONCAT(match_id, '::', COALESCE(CAST(current_game_number AS VARCHAR), 'MAPEQUIV')) as map_id
        FROM read_parquet('{sd}')
        WHERE signal = true AND settled_win IS NOT NULL
            AND (strategy_name LIKE '%winprob%gt900%' OR strategy_name LIKE '%favorite_hold_v2%')
    ),
    map_pnls AS (
        SELECT 
            map_id,
            SUM(pnl_slip_2c) as map_pnl,
            MIN(received_at_utc) as entry_time
        FROM first_entry WHERE rn = 1
        GROUP BY map_id
    ),
    cumulative AS (
        SELECT 
            map_id,
            map_pnl,
            entry_time,
            SUM(map_pnl) OVER (ORDER BY entry_time ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) as cum_pnl,
            ROW_NUMBER() OVER (ORDER BY entry_time) as seq
        FROM map_pnls
    ),
    with_peak AS (
        SELECT 
            *,
            MAX(cum_pnl) OVER (ORDER BY entry_time ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) as peak_pnl
        FROM cumulative
    )
    SELECT 
        seq,
        map_id,
        ROUND(map_pnl, 2) as map_pnl,
        ROUND(cum_pnl, 2) as cum_pnl,
        ROUND(cum_pnl - peak_pnl, 2) as drawdown
    FROM with_peak
    ORDER BY seq
""").fetchdf()
print(d4.to_string(index=False))

if not d4.empty:
    print(f"\nPeak Equity:   ${d4['cum_pnl'].max():.2f}")
    print(f"Max Drawdown:  ${d4['drawdown'].min():.2f}")
    print(f"Final Equity:  ${d4['cum_pnl'].iloc[-1]:.2f}")

# Robustness
print("\n=== ROBUSTNESS ===")
d5 = con.execute(f"""
    WITH first_entry AS (
        SELECT *,
            ROW_NUMBER() OVER (
                PARTITION BY strategy_name, 
                    CONCAT(match_id, '::', COALESCE(CAST(current_game_number AS VARCHAR), 'MAPEQUIV'))
                ORDER BY received_at_ns
            ) as rn,
            CONCAT(match_id, '::', COALESCE(CAST(current_game_number AS VARCHAR), 'MAPEQUIV')) as map_id
        FROM read_parquet('{sd}')
        WHERE signal = true AND settled_win IS NOT NULL
            AND (strategy_name LIKE '%winprob%gt900%' OR strategy_name LIKE '%favorite_hold_v2%')
    ),
    map_pnls AS (
        SELECT map_id, SUM(pnl_slip_2c) as map_pnl
        FROM first_entry WHERE rn = 1
        GROUP BY map_id
    )
    SELECT 
        ROUND(SUM(map_pnl), 2) as total_pnl,
        ROUND(SUM(map_pnl) - MAX(map_pnl), 2) as without_best,
        ROUND(SUM(map_pnl) - (
            SELECT SUM(t.map_pnl) FROM (SELECT map_pnl FROM map_pnls ORDER BY map_pnl DESC LIMIT 3) t
        ), 2) as without_top3,
        COUNT(*) as maps
    FROM map_pnls
""").fetchdf()
print(d5.to_string(index=False))

# Shadow strategies
print("\n=== SHADOW STRATEGIES: SIMULATED CONTROLLED PORTFOLIO ===")
d6 = con.execute(f"""
    WITH first_entry AS (
        SELECT *,
            ROW_NUMBER() OVER (
                PARTITION BY strategy_name, 
                    CONCAT(match_id, '::', COALESCE(CAST(current_game_number AS VARCHAR), 'MAPEQUIV'))
                ORDER BY received_at_ns
            ) as rn,
            CONCAT(match_id, '::', COALESCE(CAST(current_game_number AS VARCHAR), 'MAPEQUIV')) as map_id
        FROM read_parquet('{sd}')
        WHERE signal = true AND settled_win IS NOT NULL
            AND (strategy_name LIKE '%shadow%' OR strategy_name LIKE '%tiered%')
    )
    SELECT 
        strategy_name,
        COUNT(*) as positions,
        COUNT(DISTINCT map_id) as maps,
        ROUND(SUM(ask), 2) as stake,
        ROUND(SUM(pnl_slip_2c), 2) as pnl,
        ROUND(SUM(pnl_slip_2c) / NULLIF(SUM(ask), 0) * 100, 1) as roi_pct,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate
    FROM first_entry
    WHERE rn = 1
    GROUP BY strategy_name
    ORDER BY pnl DESC
""").fetchdf()
print(d6.to_string(index=False))

# Model calibration
print("\n=== MODEL CALIBRATION ===")
d7 = con.execute(f"""
    SELECT 
        COUNT(*) as predictions,
        ROUND(AVG(POWER(fair_prob - CAST(settled_win AS DOUBLE), 2)), 4) as brier_score,
        ROUND(1.0 - AVG(POWER(fair_prob - CAST(settled_win AS DOUBLE), 2)) / 0.25, 4) as brier_skill
    FROM read_parquet('{sd}')
    WHERE strategy_name LIKE '%winprob%' AND settled_win IS NOT NULL AND fair_prob IS NOT NULL
""").fetchdf()
print(d7.to_string(index=False))

# Edge bucket accuracy
print("\n=== EDGE BUCKET ACCURACY ===")
d8 = con.execute(f"""
    SELECT 
        CASE
            WHEN edge < 0.00 THEN '< 0%'
            WHEN edge < 0.05 THEN '0-5%'
            WHEN edge < 0.10 THEN '5-10%'
            WHEN edge < 0.20 THEN '10-20%'
            ELSE '> 20%'
        END as edge_bucket,
        MIN(edge) as sort_key,
        COUNT(*) as samples,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as actual_win_rate,
        ROUND(AVG(
            CASE WHEN CAST(settled_win AS INT) = 1 THEN 1.0 - (ask + 0.02) ELSE -(ask + 0.02) END
        ), 4) as avg_pnl
    FROM read_parquet('{sd}')
    WHERE strategy_name LIKE '%winprob%' AND settled_win IS NOT NULL
        AND ask IS NOT NULL AND edge IS NOT NULL
    GROUP BY 1
    ORDER BY sort_key
""").fetchdf()
print(d8.drop(columns=['sort_key']).to_string(index=False))

# Weekly breakdown
print("\n=== WEEKLY PnL (AI + Rule v2) ===")
d9 = con.execute(f"""
    WITH first_entry AS (
        SELECT *,
            ROW_NUMBER() OVER (
                PARTITION BY strategy_name, 
                    CONCAT(match_id, '::', COALESCE(CAST(current_game_number AS VARCHAR), 'MAPEQUIV'))
                ORDER BY received_at_ns
            ) as rn
        FROM read_parquet('{sd}')
        WHERE signal = true AND settled_win IS NOT NULL
            AND (strategy_name LIKE '%winprob%gt900%' OR strategy_name LIKE '%favorite_hold_v2%')
    )
    SELECT 
        DATE_TRUNC('week', CAST(received_at_utc AS TIMESTAMP)) as week,
        COUNT(*) as positions,
        ROUND(SUM(ask), 2) as stake,
        ROUND(SUM(pnl_slip_2c), 2) as pnl,
        ROUND(SUM(pnl_slip_2c) / NULLIF(SUM(ask), 0) * 100, 1) as roi_pct,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 3) as win_rate
    FROM first_entry WHERE rn = 1
    GROUP BY 1
    ORDER BY 1
""").fetchdf()
print(d9.to_string(index=False))

