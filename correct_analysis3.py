import duckdb

con = duckdb.connect()
pp = "logs/paper_positions/*.parquet"

# DIAGNOSTIC 1: raw vs controlled
print("=== DIAGNOSTIC: RAW SIGNAL COUNT vs CONTROLLED POSITION COUNT ===")
d1 = con.execute(f"""
    SELECT 
        strategy_name,
        COUNT(*) as total_position_rows,
        SUM(CASE WHEN blocked_reason IS NULL AND shares > 0 THEN 1 ELSE 0 END) as allowed,
        SUM(CASE WHEN blocked_reason IS NOT NULL OR shares = 0 THEN 1 ELSE 0 END) as blocked,
        COUNT(DISTINCT map_exposure_id) as unique_maps
    FROM read_parquet('{pp}', union_by_name=true)
    GROUP BY strategy_name
    ORDER BY allowed DESC
""").fetchdf()
print(d1.to_string(index=False))

# Consolidated: primary AI only 
print("\n=== PRIMARY AI (winprob_evfilter) — CONTROLLED ===")
d2 = con.execute(f"""
    SELECT 
        COUNT(*) as positions,
        COUNT(DISTINCT map_exposure_id) as unique_maps,
        COUNT(DISTINCT match_id) as unique_matches,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(AVG(entry_ask), 4) as avg_ask,
        ROUND(SUM(notional), 2) as total_stake,
        ROUND(SUM(position_pnl_2c), 2) as pnl_2c,
        ROUND(SUM(position_pnl_2c) / NULLIF(SUM(notional), 0) * 100, 1) as roi_pct
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
        AND strategy_name LIKE '%winprob%'
""").fetchdf()
print(d2.to_string(index=False))

# Consolidated: best rule-based (v2 only — no overlap)
print("\n=== BEST RULE-BASED (favorite_hold_v2 only) — CONTROLLED ===")
d3 = con.execute(f"""
    SELECT 
        COUNT(*) as positions,
        COUNT(DISTINCT map_exposure_id) as unique_maps,
        COUNT(DISTINCT match_id) as unique_matches,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(AVG(entry_ask), 4) as avg_ask,
        ROUND(SUM(notional), 2) as total_stake,
        ROUND(SUM(position_pnl_2c), 2) as pnl_2c,
        ROUND(SUM(position_pnl_2c) / NULLIF(SUM(notional), 0) * 100, 1) as roi_pct
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
        AND strategy_name LIKE '%favorite_hold_v2%'
""").fetchdf()
print(d3.to_string(index=False))

# Consolidated: benchmark AI
print("\n=== BENCHMARK AI (gettoplive) — CONTROLLED ===")
d4 = con.execute(f"""
    SELECT 
        COUNT(*) as positions,
        COUNT(DISTINCT map_exposure_id) as unique_maps,
        COUNT(DISTINCT match_id) as unique_matches,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(AVG(entry_ask), 4) as avg_ask,
        ROUND(SUM(notional), 2) as total_stake,
        ROUND(SUM(position_pnl_2c), 2) as pnl_2c,
        ROUND(SUM(position_pnl_2c) / NULLIF(SUM(notional), 0) * 100, 1) as roi_pct
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
        AND strategy_name = 'paper_market_gettoplive_mapequiv_ask20_50'
""").fetchdf()
print(d4.to_string(index=False))

# If we ran a SINGLE best portfolio (primary AI + best rule, no overlap)
print("\n=== HYPOTHETICAL: PRIMARY AI + BEST RULE (v2) PORTFOLIO ===")
d5 = con.execute(f"""
    SELECT 
        COUNT(*) as positions,
        COUNT(DISTINCT map_exposure_id) as unique_maps,
        COUNT(DISTINCT match_id) as unique_matches,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(SUM(notional), 2) as total_stake,
        ROUND(SUM(position_pnl_2c), 2) as pnl_2c,
        ROUND(SUM(position_pnl_2c) / NULLIF(SUM(notional), 0) * 100, 1) as roi_pct
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
        AND (strategy_name LIKE '%winprob%' 
             OR strategy_name LIKE '%favorite_hold_v2%')
""").fetchdf()
print(d5.to_string(index=False))

# Per-map PNL for that hypothetical portfolio
print("\n=== HYPOTHETICAL PORTFOLIO: PER-MAP PNL ===")
d6 = con.execute(f"""
    SELECT 
        map_exposure_id,
        match_id,
        COUNT(*) as positions,
        ROUND(SUM(position_pnl_2c), 2) as map_pnl,
        ROUND(SUM(notional), 2) as map_stake,
        LIST(DISTINCT strategy_name) as strategies
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
        AND (strategy_name LIKE '%winprob%' 
             OR strategy_name LIKE '%favorite_hold_v2%')
    GROUP BY map_exposure_id, match_id
    ORDER BY map_pnl DESC
""").fetchdf()
print(d6.to_string(index=False))

