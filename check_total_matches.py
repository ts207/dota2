import duckdb

con = duckdb.connect()

d1 = con.execute("""
    SELECT COUNT(DISTINCT match_id) as c FROM read_parquet('datasets/pattern_discovery_dataset/*.parquet')
""").fetchone()[0]

d2 = con.execute("""
    SELECT COUNT(DISTINCT match_id) as c FROM read_parquet('datasets/clean_executable_backtest_dataset/*.parquet')
""").fetchone()[0]

d3 = con.execute("""
    SELECT COUNT(DISTINCT match_id) as c FROM (
        SELECT match_id FROM read_parquet('datasets/pattern_discovery_dataset/*.parquet')
        UNION
        SELECT match_id FROM read_parquet('datasets/clean_executable_backtest_dataset/*.parquet')
    )
""").fetchone()[0]

print(f"Pattern Discovery Dataset: {d1} matches")
print(f"Clean Executable Backtest Dataset: {d2} matches")
print(f"Total Unique Historical Matches: {d3} matches")
