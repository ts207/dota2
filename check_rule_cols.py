import duckdb

con = duckdb.connect()

d = con.execute("""
    SELECT strategy_name, COUNT(fair_prob) as non_null_fair_prob, COUNT(*) as total
    FROM read_parquet('logs/paper_positions/*.parquet', union_by_name=true)
    WHERE strategy_name LIKE '%favorite_hold_v2%'
    GROUP BY strategy_name
""").fetchdf()

print(d.to_string(index=False))

