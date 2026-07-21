import duckdb
con = duckdb.connect()
cols = con.execute("DESCRIBE SELECT * FROM read_parquet('datasets/pattern_discovery_dataset/*.parquet') LIMIT 1").fetchdf()
print(cols['column_name'].tolist())
