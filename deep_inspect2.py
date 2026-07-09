import duckdb

con = duckdb.connect()

print("--- Match Time of Trades ---")
df2 = con.execute("""
    SELECT 
        CAST(game_time_sec / 300 AS INT) * 5 as match_minutes_bucket,
        strategy_name,
        COUNT(*) as trades,
        SUM(pnl_slip_2c) as pnl_with_slip,
        AVG(CAST(settled_win AS INT)) as win_rate
    FROM read_parquet('logs/paper_validation_settled_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg/*.parquet')
    WHERE signal = true AND settled_win IS NOT NULL
    GROUP BY 1, 2
    ORDER BY pnl_with_slip DESC
    LIMIT 15
""").fetchdf()
print(df2.to_string())
