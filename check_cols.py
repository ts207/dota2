import duckdb
con = duckdb.connect()
cols = con.execute("DESCRIBE SELECT * FROM read_parquet('datasets/clean_executable_backtest_dataset/*.parquet') LIMIT 1").fetchdf()
print("Columns in dataset:")
print(cols['column_name'].tolist())
