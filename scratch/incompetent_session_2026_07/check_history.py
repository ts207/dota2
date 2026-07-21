import duckdb
import pandas as pd
import json

con = duckdb.connect()

print("=== CHECKING HISTORICAL REPORTS ===")
try:
    with open('pattern_strategy_validation.md', 'r') as f:
        content = f.read()
        lines = [l for l in content.split('\n') if 'favorite_hold' in l or 'winprob' in l]
        print("From pattern_strategy_validation.md:")
        print('\n'.join(lines[:10]))
except Exception as e:
    pass

try:
    d = con.execute("""
        SELECT * 
        FROM read_csv_auto('pattern_strategy_validation_trades.csv') 
        WHERE strategy_name LIKE '%favorite_hold_v2%' OR strategy_name LIKE '%winprob%gt900%'
        LIMIT 5
    """).fetchdf()
    print("\nFrom pattern_strategy_validation_trades.csv:")
    print(d)
except Exception as e:
    pass

