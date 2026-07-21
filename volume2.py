import duckdb
con = duckdb.connect()
sd = "logs/paper_validation_settled_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg/latest.parquet"

# Of the 10 matches observed, why did 5 have ZERO trading signals?
print("=== MATCHES WITHOUT ANY SIGNALS ===")
d = con.execute(f"""
    WITH match_summary AS (
        SELECT 
            match_id,
            MAX(received_at_utc) as latest,
            COUNT(*) as total_rows,
            SUM(CASE WHEN signal = true THEN 1 ELSE 0 END) as total_signals,
            -- Check which filters killed signals
            MAX(game_time_sec) as max_game_time,
            AVG(CASE WHEN ask BETWEEN 0.20 AND 0.50 THEN 1.0 ELSE 0.0 END) as pct_in_ask_range,
            AVG(ask) as avg_ask
        FROM read_parquet('{sd}')
        GROUP BY match_id
    )
    SELECT * FROM match_summary
    ORDER BY total_signals
""").fetchdf()
print(d.to_string(index=False))

# Date coverage: are we just not seeing enough games?
print("\n=== DATE COVERAGE (distinct days with data) ===")
d2 = con.execute(f"""
    SELECT 
        CAST(received_at_utc AS DATE) as date,
        COUNT(DISTINCT match_id) as matches
    FROM read_parquet('{sd}')
    GROUP BY 1
    ORDER BY 1
""").fetchdf()
print(d2.to_string(index=False))

