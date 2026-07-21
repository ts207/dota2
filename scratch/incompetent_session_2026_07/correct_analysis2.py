import duckdb

con = duckdb.connect()
pp = "logs/paper_positions/*.parquet"

# DIAGNOSTIC 1: controlled positions only (blocked_reason IS NULL, shares > 0)
print("=== DIAGNOSTIC: RAW vs CONTROLLED ===")
d1 = con.execute(f"""
    SELECT
        COUNT(*) as total_position_rows,
        SUM(CASE WHEN blocked_reason IS NULL AND shares > 0 THEN 1 ELSE 0 END) as allowed_positions,
        SUM(CASE WHEN blocked_reason IS NOT NULL OR shares = 0 THEN 1 ELSE 0 END) as blocked_positions,
        COUNT(DISTINCT map_exposure_id) as unique_maps
    FROM read_parquet('{pp}', union_by_name=true)
""").fetchdf()
print(d1.to_string(index=False))

# DIAGNOSTIC 2: duplicate entries per canonical_exposure_id per strategy
print("\n=== DIAGNOSTIC: DUPLICATES PER MAP PER STRATEGY ===")
d2 = con.execute(f"""
    SELECT 
        strategy_name,
        COUNT(*) as positions,
        COUNT(DISTINCT map_exposure_id) as unique_maps,
        ROUND(COUNT(*) * 1.0 / NULLIF(COUNT(DISTINCT map_exposure_id), 0), 2) as entries_per_map
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE blocked_reason IS NULL AND shares > 0
    GROUP BY strategy_name
    ORDER BY positions DESC
""").fetchdf()
print(d2.to_string(index=False))

# REAL ANALYSIS: controlled positions only, settled, one per map per strategy
print("\n=== REAL STRATEGY PERFORMANCE (controlled positions only) ===")
d3 = con.execute(f"""
    SELECT 
        strategy_name,
        candidate_group,
        COUNT(*) as positions,
        COUNT(DISTINCT map_exposure_id) as unique_maps,
        COUNT(DISTINCT match_id) as unique_matches,
        SUM(CASE WHEN settled_win IS NOT NULL THEN 1 ELSE 0 END) as settled,
        ROUND(AVG(CASE WHEN settled_win IS NOT NULL THEN CAST(settled_win AS DOUBLE) END), 4) as win_rate,
        ROUND(AVG(entry_ask), 4) as avg_ask,
        ROUND(SUM(notional), 2) as total_stake,
        ROUND(SUM(position_pnl_2c), 2) as pnl_2c,
        ROUND(SUM(position_pnl_2c) / NULLIF(SUM(notional), 0) * 100, 1) as roi_pct,
        ROUND(AVG(position_pnl_2c), 4) as avg_pnl_per_pos,
        ROUND(AVG(game_time_sec), 0) as avg_entry_minute_sec
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
    GROUP BY strategy_name, candidate_group
    ORDER BY SUM(position_pnl_2c) DESC
""").fetchdf()
print(d3.to_string(index=False))

# PER-MAP PNL (aggregated across all allowed strategies per map)
print("\n=== PER-MAP PNL (all allowed strategies combined) ===")
d4 = con.execute(f"""
    SELECT 
        map_exposure_id,
        match_id,
        COUNT(*) as positions,
        LIST(DISTINCT strategy_name) as strategies,
        ROUND(SUM(position_pnl_2c), 2) as map_pnl,
        ROUND(SUM(notional), 2) as map_stake
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
    GROUP BY map_exposure_id, match_id
    ORDER BY map_pnl DESC
""").fetchdf()
print(d4.to_string(index=False))

# TIME OF DAY at map level
print("\n=== TIME OF DAY (map-level, not row-level) ===")
d5 = con.execute(f"""
    SELECT 
        hour_utc,
        COUNT(*) as maps,
        ROUND(SUM(map_pnl), 2) as pnl_2c,
        ROUND(AVG(map_pnl), 2) as avg_pnl_per_map
    FROM (
        SELECT 
            map_exposure_id,
            EXTRACT(HOUR FROM CAST(MIN(entry_received_at_utc) AS TIMESTAMP)) as hour_utc,
            SUM(position_pnl_2c) as map_pnl
        FROM read_parquet('{pp}', union_by_name=true)
        WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
        GROUP BY map_exposure_id
    )
    GROUP BY hour_utc
    ORDER BY hour_utc
""").fetchdf()
print(d5.to_string(index=False))

# GAME TIME at map level
print("\n=== GAME TIME (map-level) ===")
d6 = con.execute(f"""
    SELECT
        CAST(avg_entry_min / 5 AS INT) * 5 as minute_bucket,
        COUNT(*) as maps,
        ROUND(SUM(map_pnl), 2) as pnl_2c,
        ROUND(AVG(map_pnl), 2) as avg_pnl_per_map
    FROM (
        SELECT 
            map_exposure_id,
            AVG(game_time_sec) / 60.0 as avg_entry_min,
            SUM(position_pnl_2c) as map_pnl
        FROM read_parquet('{pp}', union_by_name=true)
        WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
        GROUP BY map_exposure_id
    )
    GROUP BY 1
    ORDER BY 1
""").fetchdf()
print(d6.to_string(index=False))

