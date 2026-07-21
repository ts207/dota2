import duckdb

con = duckdb.connect()

print("== Clean Executable Backtest Dataset ==")
try:
    d = con.execute("SELECT COUNT(DISTINCT match_id) FROM read_parquet('datasets/clean_executable_backtest_dataset/*.parquet')").fetchone()[0]
    print(f"Matches: {d}")
except Exception as e:
    print(e)
    
