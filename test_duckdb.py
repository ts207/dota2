import duckdb
from pathlib import Path
import pandas as pd
import time

logs_root = Path("logs")
decisions_path = logs_root / "paper_validation_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg" / "*.parquet"
sides_path = logs_root / "live_settled_side_snapshots" / "latest.parquet"

con = duckdb.connect()

start = time.time()
df = con.execute(f"""
    SELECT 
        d.* EXCLUDE (settled_win),
        COALESCE(d.settled_win, s.settled_win) AS settled_win
    FROM read_parquet('{decisions_path}', union_by_name=true) d
    LEFT JOIN (
        SELECT 
            CAST(match_id AS VARCHAR) AS match_id, 
            CAST(market_id AS VARCHAR) AS market_id, 
            CAST(token_id AS VARCHAR) AS token_id, 
            CAST(received_at_ns AS VARCHAR) AS received_at_ns, 
            ANY_VALUE(settled_win) as settled_win
        FROM read_parquet('{sides_path}')
        GROUP BY 1, 2, 3, 4
    ) s 
    ON CAST(d.match_id AS VARCHAR) = s.match_id 
       AND CAST(d.market_id AS VARCHAR) = s.market_id 
       AND CAST(d.token_id AS VARCHAR) = s.token_id 
       AND CAST(d.received_at_ns AS VARCHAR) = s.received_at_ns
""").fetchdf()
print("DuckDB joined in:", time.time() - start)
print("Rows:", len(df))
print(df.head())
