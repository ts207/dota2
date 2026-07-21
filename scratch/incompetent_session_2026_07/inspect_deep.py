import duckdb
con = duckdb.connect()

print("== pattern_discovery_dataset schema ==")
df = con.execute("DESCRIBE SELECT * FROM read_parquet('datasets/pattern_discovery_dataset/*.parquet') LIMIT 1").fetchdf()
print(df['column_name'].tolist())

