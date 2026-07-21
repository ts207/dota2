import duckdb

con = duckdb.connect()

d = con.execute("""
    SELECT 
        COUNT(DISTINCT match_id) as total_matches,
        COUNT(DISTINCT CASE WHEN book_best_ask IS NOT NULL THEN match_id ELSE NULL END) as matches_with_book,
        COUNT(*) as total_rows,
        SUM(CASE WHEN book_best_ask IS NOT NULL THEN 1 ELSE 0 END) as rows_with_book
    FROM read_parquet('datasets/pattern_discovery_dataset/*.parquet')
""").fetchdf()
print("Pattern Discovery Dataset:")
print(d.to_string(index=False))

d2 = con.execute("""
    SELECT 
        COUNT(DISTINCT match_id) as total_matches,
        COUNT(DISTINCT CASE WHEN book_best_ask IS NOT NULL THEN match_id ELSE NULL END) as matches_with_book,
        COUNT(*) as total_rows,
        SUM(CASE WHEN book_best_ask IS NOT NULL THEN 1 ELSE 0 END) as rows_with_book
    FROM read_parquet('datasets/clean_executable_backtest_dataset/*.parquet')
""").fetchdf()
print("\nClean Executable Dataset:")
print(d2.to_string(index=False))

