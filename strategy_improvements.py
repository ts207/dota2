import duckdb

con = duckdb.connect()
pp = "logs/paper_positions/*.parquet"
settled = "logs/paper_validation_settled_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg/latest.parquet"

# 1. Why does Primary AI only fire 7 times out of 33 maps?
# Look at all maps where it had a signal but was blocked vs allowed
print("=== PRIMARY AI: WHY SO FEW POSITIONS? ===")
d1 = con.execute(f"""
    SELECT 
        blocked_reason,
        COUNT(*) as count,
        ROUND(AVG(edge), 4) as avg_edge,
        ROUND(AVG(entry_ask), 4) as avg_ask
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE strategy_name LIKE '%winprob%'
    GROUP BY blocked_reason
    ORDER BY count DESC
""").fetchdf()
print(d1.to_string(index=False))

# 2. What edge/ask did the 7 allowed AI positions have vs the blocked ones?
print("\n=== PRIMARY AI: ALLOWED vs BLOCKED DETAIL ===")
d2 = con.execute(f"""
    SELECT 
        map_exposure_id,
        CASE WHEN blocked_reason IS NULL AND shares > 0 THEN 'ALLOWED' ELSE 'BLOCKED' END as status,
        blocked_reason,
        ROUND(entry_ask, 4) as ask,
        ROUND(edge, 4) as edge,
        ROUND(fair_prob, 4) as fair_prob,
        ROUND(game_time_sec / 60.0, 1) as entry_min,
        settled_win,
        ROUND(position_pnl_2c, 2) as pnl
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE strategy_name LIKE '%winprob%'
    ORDER BY map_exposure_id, status
""").fetchdf()
print(d2.to_string(index=False))

# 3. Benchmark AI has 25.4% ROI on 28 positions - why isn't it in the portfolio?
print("\n=== BENCHMARK AI: FULL DETAIL ===")
d3 = con.execute(f"""
    SELECT 
        map_exposure_id,
        ROUND(entry_ask, 4) as ask,
        ROUND(edge, 4) as edge,
        side,
        settled_win,
        ROUND(position_pnl_2c, 2) as pnl,
        ROUND(game_time_sec / 60.0, 1) as entry_min
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE strategy_name = 'paper_market_gettoplive_mapequiv_ask20_50'
        AND blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
    ORDER BY pnl DESC
""").fetchdf()
print(d3.to_string(index=False))

# 4. Rule v2 losing maps - what went wrong?
print("\n=== RULE V2: LOSING MAPS DETAIL ===")
d4 = con.execute(f"""
    SELECT 
        map_exposure_id,
        side,
        ROUND(entry_ask, 4) as ask,
        ROUND(game_time_sec / 60.0, 1) as entry_min,
        ROUND(side_mom_100, 0) as mom_100,
        ROUND(side_kill_mom, 1) as kill_mom,
        settled_win,
        ROUND(position_pnl_2c, 2) as pnl
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE strategy_name LIKE '%favorite_hold_v2%'
        AND blocked_reason IS NULL AND shares > 0 
        AND settled_win IS NOT NULL
        AND position_pnl_2c < 0
    ORDER BY pnl
""").fetchdf()
print(d4.to_string(index=False))

# 5. What if we tightened v2 to only enter when ask >= 0.55?
print("\n=== RULE V2: WHAT IF ask >= 0.55 FILTER? ===")
d5 = con.execute(f"""
    SELECT 
        CASE WHEN entry_ask >= 0.55 THEN 'ask>=0.55' ELSE 'ask<0.55' END as bucket,
        COUNT(*) as positions,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(SUM(notional), 2) as stake,
        ROUND(SUM(position_pnl_2c), 2) as pnl,
        ROUND(SUM(position_pnl_2c) / NULLIF(SUM(notional), 0) * 100, 1) as roi_pct
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE strategy_name LIKE '%favorite_hold_v2%'
        AND blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
    GROUP BY 1
    ORDER BY 1
""").fetchdf()
print(d5.to_string(index=False))

# 6. What if we lowered AI threshold from 0.05 to see more trades?
print("\n=== PRIMARY AI: EDGE DISTRIBUTION OF ALL RAW SIGNALS ===")
d6 = con.execute(f"""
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
        ROUND(SUM(pnl_slip_2c), 2) as raw_pnl,
        COUNT(DISTINCT match_id) as unique_matches
    FROM read_parquet('{settled}')
    WHERE strategy_name LIKE '%winprob%' AND settled_win IS NOT NULL
    GROUP BY 1
    ORDER BY MIN(CAST(edge AS DOUBLE))
""").fetchdf()
print(d6.to_string(index=False))

# 7. What maps did benchmark fire on that v2+AI did not?
print("\n=== BENCHMARK EXCLUSIVE MAPS (not covered by v2 or AI) ===")
d7 = con.execute(f"""
    WITH v2_ai_maps AS (
        SELECT DISTINCT map_exposure_id 
        FROM read_parquet('{pp}', union_by_name=true)
        WHERE blocked_reason IS NULL AND shares > 0
            AND (strategy_name LIKE '%winprob%' OR strategy_name LIKE '%favorite_hold_v2%')
    ),
    bench_maps AS (
        SELECT map_exposure_id, entry_ask, edge, side, settled_win, position_pnl_2c, game_time_sec
        FROM read_parquet('{pp}', union_by_name=true)
        WHERE strategy_name = 'paper_market_gettoplive_mapequiv_ask20_50'
            AND blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
    )
    SELECT 
        b.map_exposure_id,
        ROUND(b.entry_ask, 2) as ask,
        ROUND(b.edge, 4) as edge,
        b.side,
        b.settled_win,
        ROUND(b.position_pnl_2c, 2) as pnl,
        ROUND(b.game_time_sec / 60.0, 1) as entry_min,
        CASE WHEN v.map_exposure_id IS NOT NULL THEN 'OVERLAP' ELSE 'EXCLUSIVE' END as coverage
    FROM bench_maps b
    LEFT JOIN v2_ai_maps v ON b.map_exposure_id = v.map_exposure_id
    ORDER BY coverage, pnl DESC
""").fetchdf()
print(d7.to_string(index=False))

