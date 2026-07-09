import duckdb

con = duckdb.connect()

print("--- Strategy Performance Summary ---")
df_summary = con.execute("""
    SELECT 
        strategy_name,
        COUNT(*) as total_rows,
        SUM(CASE WHEN signal = true THEN 1 ELSE 0 END) as trades,
        SUM(CASE WHEN signal = true AND settled_win IS NOT NULL THEN 1 ELSE 0 END) as settled_trades,
        AVG(CASE WHEN signal = true AND settled_win IS NOT NULL THEN CAST(settled_win AS INT) ELSE NULL END) as win_rate,
        SUM(paper_pnl_per_share) as raw_pnl,
        SUM(pnl_slip_2c) as pnl_with_slip
    FROM read_parquet('logs/paper_validation_settled_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg/*.parquet')
    GROUP BY strategy_name
    ORDER BY pnl_with_slip DESC
""").fetchdf()
print(df_summary.to_string())

print("\n--- Market Concentration of Trades ---")
df_markets = con.execute("""
    SELECT 
        label_market_bucket,
        COUNT(*) as trades,
        SUM(pnl_slip_2c) as pnl_with_slip
    FROM read_parquet('logs/paper_validation_settled_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg/*.parquet')
    WHERE signal = true AND settled_win IS NOT NULL
    GROUP BY label_market_bucket
    ORDER BY pnl_with_slip DESC
""").fetchdf()
print(df_markets.to_string())

