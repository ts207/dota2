import duckdb

con = duckdb.connect()

pp = "logs/paper_positions/*.parquet"
sd = "logs/paper_validation_settled_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg/latest.parquet"

###############################################################################
# SECTION 1: OVERALL PORTFOLIO SUMMARY
###############################################################################
print("=" * 80)
print("SECTION 1: OVERALL PORTFOLIO SUMMARY (paper_positions)")
print("=" * 80)

d1 = con.execute(f"""
    SELECT 
        COUNT(*) as total_rows,
        COUNT(DISTINCT map_exposure_id) as unique_maps,
        COUNT(DISTINCT strategy_name) as strategies,
        MIN(entry_received_at_utc) as earliest_entry,
        MAX(entry_received_at_utc) as latest_entry,
        SUM(CASE WHEN blocked_reason IS NULL AND shares > 0 THEN 1 ELSE 0 END) as total_allowed,
        SUM(CASE WHEN settled_win IS NOT NULL AND blocked_reason IS NULL AND shares > 0 THEN 1 ELSE 0 END) as total_settled
    FROM read_parquet('{pp}', union_by_name=true)
""").fetchdf()
print(d1.to_string(index=False))

###############################################################################
# SECTION 2: PER-STRATEGY PERFORMANCE
###############################################################################
print("\n" + "=" * 80)
print("SECTION 2: PER-STRATEGY PERFORMANCE")
print("=" * 80)

d2 = con.execute(f"""
    SELECT 
        strategy_name,
        COUNT(*) as total_rows,
        SUM(CASE WHEN blocked_reason IS NULL AND shares > 0 THEN 1 ELSE 0 END) as allowed,
        COUNT(DISTINCT map_exposure_id) as unique_maps,
        ROUND(SUM(CASE WHEN blocked_reason IS NULL AND shares > 0 THEN notional ELSE 0 END), 2) as total_stake,
        ROUND(SUM(CASE WHEN blocked_reason IS NULL AND shares > 0 THEN position_pnl_2c ELSE 0 END), 2) as pnl_2c,
        ROUND(
            SUM(CASE WHEN blocked_reason IS NULL AND shares > 0 THEN position_pnl_2c ELSE 0 END) /
            NULLIF(SUM(CASE WHEN blocked_reason IS NULL AND shares > 0 THEN notional ELSE 0 END), 0) * 100, 1
        ) as roi_pct,
        ROUND(AVG(CASE WHEN blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL THEN CAST(settled_win AS DOUBLE) END), 4) as win_rate,
        SUM(CASE WHEN blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL THEN CAST(settled_win AS INT) ELSE 0 END) as wins,
        SUM(CASE WHEN blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL AND settled_win = false THEN 1 ELSE 0 END) as losses
    FROM read_parquet('{pp}', union_by_name=true)
    GROUP BY strategy_name
    ORDER BY pnl_2c DESC
""").fetchdf()
print(d2.to_string(index=False))

###############################################################################
# SECTION 3: COMBINED ACTIVE PORTFOLIO (AI + RULE V2)
###############################################################################
print("\n" + "=" * 80)
print("SECTION 3: COMBINED ACTIVE PORTFOLIO (AI + Rule v2)")
print("=" * 80)

d3 = con.execute(f"""
    SELECT
        COUNT(*) as positions,
        COUNT(DISTINCT map_exposure_id) as unique_maps,
        SUM(CAST(settled_win AS INT)) as wins,
        COUNT(*) - SUM(CAST(settled_win AS INT)) as losses,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as win_rate,
        ROUND(SUM(notional), 2) as total_stake,
        ROUND(SUM(position_pnl_2c), 2) as pnl_2c,
        ROUND(SUM(position_pnl_2c) / NULLIF(SUM(notional), 0) * 100, 1) as roi_pct,
        ROUND(MIN(position_pnl_2c), 2) as worst_trade,
        ROUND(MAX(position_pnl_2c), 2) as best_trade,
        ROUND(AVG(position_pnl_2c), 3) as avg_pnl_per_trade
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
        AND (strategy_name LIKE '%winprob%gt900%' OR strategy_name LIKE '%favorite_hold_v2%')
""").fetchdf()
print(d3.to_string(index=False))

###############################################################################
# SECTION 4: SHADOW STRATEGY PERFORMANCE (NEW DATA SINCE JULY 7)
###############################################################################
print("\n" + "=" * 80)
print("SECTION 4: SHADOW STRATEGY PERFORMANCE")
print("=" * 80)

d4 = con.execute(f"""
    SELECT 
        strategy_name,
        SUM(CASE WHEN blocked_reason IS NULL AND shares > 0 THEN 1 ELSE 0 END) as allowed,
        COUNT(DISTINCT map_exposure_id) as unique_maps,
        ROUND(SUM(CASE WHEN blocked_reason IS NULL AND shares > 0 THEN notional ELSE 0 END), 2) as total_stake,
        ROUND(SUM(CASE WHEN blocked_reason IS NULL AND shares > 0 THEN position_pnl_2c ELSE 0 END), 2) as pnl_2c,
        ROUND(
            SUM(CASE WHEN blocked_reason IS NULL AND shares > 0 THEN position_pnl_2c ELSE 0 END) /
            NULLIF(SUM(CASE WHEN blocked_reason IS NULL AND shares > 0 THEN notional ELSE 0 END), 0) * 100, 1
        ) as roi_pct,
        ROUND(AVG(CASE WHEN blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL THEN CAST(settled_win AS DOUBLE) END), 4) as win_rate
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE strategy_name LIKE '%shadow%' OR strategy_name LIKE '%tiered%'
    GROUP BY strategy_name
    ORDER BY pnl_2c DESC
""").fetchdf()
print(d4.to_string(index=False))

###############################################################################
# SECTION 5: PER-MAP PNL (Combined Active, sorted by entry time)
###############################################################################
print("\n" + "=" * 80)
print("SECTION 5: PER-MAP PnL (AI + v2, chronological)")
print("=" * 80)

d5 = con.execute(f"""
    SELECT 
        map_exposure_id,
        COUNT(*) as positions,
        STRING_AGG(DISTINCT 
            CASE 
                WHEN strategy_name LIKE '%winprob%' THEN 'AI'
                ELSE 'Rule'
            END, '+') as strats,
        ROUND(SUM(notional), 2) as stake,
        ROUND(SUM(position_pnl_2c), 2) as pnl,
        MIN(entry_received_at_utc) as entry_time
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
        AND (strategy_name LIKE '%winprob%gt900%' OR strategy_name LIKE '%favorite_hold_v2%')
    GROUP BY map_exposure_id
    ORDER BY entry_time
""").fetchdf()
print(d5.to_string(index=False))

###############################################################################
# SECTION 6: DRAWDOWN & CUMULATIVE EQUITY CURVE
###############################################################################
print("\n" + "=" * 80)
print("SECTION 6: DRAWDOWN & EQUITY CURVE")
print("=" * 80)

d6 = con.execute(f"""
    WITH ordered AS (
        SELECT 
            map_exposure_id,
            SUM(position_pnl_2c) as map_pnl,
            MIN(entry_received_at_utc) as entry_time
        FROM read_parquet('{pp}', union_by_name=true)
        WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
            AND (strategy_name LIKE '%winprob%gt900%' OR strategy_name LIKE '%favorite_hold_v2%')
        GROUP BY map_exposure_id
        ORDER BY entry_time
    ),
    cumulative AS (
        SELECT 
            map_exposure_id,
            entry_time,
            map_pnl,
            SUM(map_pnl) OVER (ORDER BY entry_time ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) as cum_pnl,
            ROW_NUMBER() OVER (ORDER BY entry_time) as seq
        FROM ordered
    ),
    with_peak AS (
        SELECT 
            *,
            MAX(cum_pnl) OVER (ORDER BY entry_time ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) as peak_pnl
        FROM cumulative
    )
    SELECT 
        seq as trade_num,
        map_exposure_id,
        ROUND(map_pnl, 2) as map_pnl,
        ROUND(cum_pnl, 2) as cum_pnl,
        ROUND(peak_pnl, 2) as peak,
        ROUND(cum_pnl - peak_pnl, 2) as drawdown
    FROM with_peak
    ORDER BY seq
""").fetchdf()
print(d6.to_string(index=False))

# Summary stats
print(f"\nPeak Equity:   ${d6['cum_pnl'].max():.2f}")
print(f"Max Drawdown:  ${d6['drawdown'].min():.2f}")
print(f"Final Equity:  ${d6['cum_pnl'].iloc[-1]:.2f}")
print(f"Recovery from max DD: {'YES' if d6['drawdown'].iloc[-1] == 0 else 'NO (current DD: $' + str(round(d6['drawdown'].iloc[-1], 2)) + ')'}")

###############################################################################
# SECTION 7: ROBUSTNESS CHECKS
###############################################################################
print("\n" + "=" * 80)
print("SECTION 7: ROBUSTNESS CHECKS")
print("=" * 80)

d7 = con.execute(f"""
    WITH map_pnls AS (
        SELECT 
            map_exposure_id,
            SUM(position_pnl_2c) as map_pnl
        FROM read_parquet('{pp}', union_by_name=true)
        WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
            AND (strategy_name LIKE '%winprob%gt900%' OR strategy_name LIKE '%favorite_hold_v2%')
        GROUP BY map_exposure_id
    )
    SELECT 
        ROUND(SUM(map_pnl), 2) as total_pnl,
        ROUND(SUM(map_pnl) - MAX(map_pnl), 2) as pnl_without_best,
        ROUND(SUM(map_pnl) - (
            SELECT SUM(t.map_pnl) FROM (SELECT map_pnl FROM map_pnls ORDER BY map_pnl DESC LIMIT 3) t
        ), 2) as pnl_without_top3,
        ROUND(SUM(map_pnl) + MIN(map_pnl), 2) as pnl_without_worst,
        COUNT(*) as total_maps
    FROM map_pnls
""").fetchdf()
print(d7.to_string(index=False))

###############################################################################
# SECTION 8: AI MODEL CALIBRATION (Brier Score)
###############################################################################
print("\n" + "=" * 80)
print("SECTION 8: AI MODEL CALIBRATION")
print("=" * 80)

d8 = con.execute(f"""
    SELECT 
        COUNT(*) as predictions,
        ROUND(AVG(POWER(fair_prob - CAST(settled_win AS DOUBLE), 2)), 4) as brier_score,
        ROUND(AVG(POWER(0.5 - CAST(settled_win AS DOUBLE), 2)), 4) as random_brier,
        ROUND(1.0 - AVG(POWER(fair_prob - CAST(settled_win AS DOUBLE), 2)) / 0.25, 4) as brier_skill_score
    FROM read_parquet('{sd}')
    WHERE strategy_name LIKE '%winprob%' AND settled_win IS NOT NULL AND fair_prob IS NOT NULL
""").fetchdf()
print(d8.to_string(index=False))

###############################################################################
# SECTION 9: EDGE BUCKET ACCURACY
###############################################################################
print("\n" + "=" * 80)
print("SECTION 9: EDGE BUCKET ACCURACY (Is edge still predictive?)")
print("=" * 80)

d9 = con.execute(f"""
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
        ROUND(AVG(ask), 4) as avg_ask,
        ROUND(AVG(
            CASE WHEN CAST(settled_win AS INT) = 1 THEN 1.0 - (ask + 0.02) ELSE -(ask + 0.02) END
        ), 4) as avg_pnl_per_trade
    FROM read_parquet('{sd}')
    WHERE strategy_name LIKE '%winprob%' AND settled_win IS NOT NULL
        AND ask IS NOT NULL AND edge IS NOT NULL
    GROUP BY 1
    ORDER BY sort_key
""").fetchdf()
print(d9.drop(columns=['sort_key']).to_string(index=False))

###############################################################################
# SECTION 10: DATA FRESHNESS & VOLUME
###############################################################################
print("\n" + "=" * 80)
print("SECTION 10: DATA FRESHNESS & PIPELINE HEALTH")
print("=" * 80)

d10 = con.execute(f"""
    SELECT 
        COUNT(*) as total_rows,
        COUNT(DISTINCT match_id) as unique_matches,
        SUM(CASE WHEN settled_win IS NOT NULL THEN 1 ELSE 0 END) as settled_rows,
        MAX(received_at_utc) as latest_data
    FROM read_parquet('{sd}')
""").fetchdf()
print("Settled Decisions:")
print(d10.to_string(index=False))

# Paper positions freshness
d10b = con.execute(f"""
    SELECT 
        MAX(entry_received_at_utc) as latest_position,
        COUNT(DISTINCT map_exposure_id) as total_maps
    FROM read_parquet('{pp}', union_by_name=true)
""").fetchdf()
print("\nPaper Positions:")
print(d10b.to_string(index=False))

###############################################################################
# SECTION 11: WEEKLY PnL BREAKDOWN
###############################################################################
print("\n" + "=" * 80)
print("SECTION 11: WEEKLY PnL BREAKDOWN (AI + Rule v2)")
print("=" * 80)

d11 = con.execute(f"""
    SELECT 
        DATE_TRUNC('week', CAST(entry_received_at_utc AS TIMESTAMP)) as week,
        COUNT(*) as positions,
        COUNT(DISTINCT map_exposure_id) as maps,
        ROUND(SUM(notional), 2) as stake,
        ROUND(SUM(position_pnl_2c), 2) as pnl,
        ROUND(SUM(position_pnl_2c) / NULLIF(SUM(notional), 0) * 100, 1) as roi_pct,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 3) as win_rate
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
        AND (strategy_name LIKE '%winprob%gt900%' OR strategy_name LIKE '%favorite_hold_v2%')
    GROUP BY 1
    ORDER BY 1
""").fetchdf()
print(d11.to_string(index=False))

