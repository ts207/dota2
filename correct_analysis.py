import duckdb

con = duckdb.connect()

# First: what data do we actually have in paper_positions?
print("=== PAPER POSITIONS SCHEMA ===")
cols = con.execute("""
    SELECT column_name, column_type 
    FROM (DESCRIBE SELECT * FROM read_parquet('logs/paper_positions/*.parquet', union_by_name=true))
""").fetchdf()
print(cols.to_string(index=False))

print("\n=== PAPER POSITIONS ROW COUNT ===")
cnt = con.execute("""
    SELECT COUNT(*) as rows FROM read_parquet('logs/paper_positions/*.parquet', union_by_name=true)
""").fetchdf()
print(cnt.to_string(index=False))

print("\n=== SAMPLE ROWS ===")
sample = con.execute("""
    SELECT * FROM read_parquet('logs/paper_positions/*.parquet', union_by_name=true) LIMIT 3
""").fetchdf()
for col in sample.columns:
    for i in range(min(3, len(sample))):
        print(f"  row{i}.{col} = {sample[col].iloc[i]}")
    print()

