import duckdb
con = duckdb.connect()
d = con.execute("""
    SELECT COUNT(DISTINCT match_id) as matches, COUNT(*) as rows
    FROM read_parquet('datasets/clean_executable_backtest_dataset/*.parquet')
""").fetchdf()
print("Clean Executable Backtest Dataset (used for simple backtests):")
print(d.to_string(index=False))

d2 = con.execute("""
    SELECT COUNT(DISTINCT match_id) as matches, COUNT(*) as rows
    FROM read_parquet('datasets/pattern_discovery_dataset/*.parquet')
""").fetchdf()
print("\nPattern Discovery Dataset (used for ML training):")
print(d2.to_string(index=False))
