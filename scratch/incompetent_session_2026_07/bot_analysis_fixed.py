import duckdb
from datetime import datetime, timezone
import subprocess

con = duckdb.connect()
pp = "logs/paper_positions/*.parquet"
sd = "logs/paper_validation_settled_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg/latest.parquet"

print("=== DRAWDOWN ANALYSIS (cumulative PnL) ===")
d4 = con.execute(f"""
    WITH ordered AS (
        SELECT 
            map_exposure_id,
            SUM(position_pnl_2c) as map_pnl,
            MIN(entry_received_at_utc) as entry_time
        FROM read_parquet('{pp}', union_by_name=true)
        WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
            AND (strategy_name LIKE '%winprob%gt900%' OR strategy_name LIKE '%favorite_hold_v2%')
        GROUP BY map_exposure_id
        ORDER BY entry_time
    ),
    cumulative AS (
        SELECT 
            map_exposure_id,
            map_pnl,
            SUM(map_pnl) OVER (ORDER BY entry_time) as cum_pnl
        FROM ordered
    ),
    drawdown AS (
        SELECT 
            map_exposure_id,
            cum_pnl,
            MAX(cum_pnl) OVER (ORDER BY map_exposure_id ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) as peak_pnl
        FROM cumulative
    )
    SELECT 
        ROUND(MAX(cum_pnl), 2) as peak_equity,
        ROUND(MIN(cum_pnl - peak_pnl), 2) as max_drawdown,
        ROUND((SELECT cum_pnl FROM cumulative ORDER BY map_exposure_id DESC LIMIT 1), 2) as final_pnl
    FROM drawdown
""").fetchdf()
print(d4.to_string(index=False))

print("\n=== ROBUSTNESS CHECK ===")
d5 = con.execute(f"""
    WITH map_pnls AS (
        SELECT 
            map_exposure_id,
            SUM(position_pnl_2c) as map_pnl
        FROM read_parquet('{pp}', union_by_name=true)
        WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
            AND (strategy_name LIKE '%winprob%gt900%' OR strategy_name LIKE '%favorite_hold_v2%')
        GROUP BY map_exposure_id
    )
    SELECT 
        ROUND(SUM(map_pnl), 2) as total_pnl,
        ROUND(SUM(map_pnl) - MAX(map_pnl), 2) as pnl_without_best_map,
        ROUND(SUM(map_pnl) - (
            SELECT SUM(top3.map_pnl) FROM (SELECT map_pnl FROM map_pnls ORDER BY map_pnl DESC LIMIT 3) top3
        ), 2) as pnl_without_top3
    FROM map_pnls
""").fetchdf()
print(d5.to_string(index=False))

print("\n=== NEW SHADOW STRATEGIES ===")
d6 = con.execute(f"""
    SELECT strategy_name, COUNT(*) as rows
    FROM read_parquet('{pp}', union_by_name=true)
    WHERE strategy_name LIKE '%gt600%shadow%' 
       OR strategy_name LIKE '%tiered_mom%'
    GROUP BY strategy_name
""").fetchdf()
if d6.empty:
    print("No data yet — shadows will start collecting on next new matches")
else:
    print(d6.to_string(index=False))

print("\n=== SETTLED DECISIONS FRESHNESS ===")
d7 = con.execute(f"""
    SELECT 
        COUNT(*) as total_rows,
        COUNT(DISTINCT match_id) as unique_matches,
        SUM(CASE WHEN signal = true THEN 1 ELSE 0 END) as total_signals,
        SUM(CASE WHEN settled_win IS NOT NULL THEN 1 ELSE 0 END) as settled_rows,
        MAX(received_at_utc) as latest_data
    FROM read_parquet('{sd}')
""").fetchdf()
print(d7.to_string(index=False))

print("\n=== STREAK ANALYSIS (AI + v2) ===")
d8 = con.execute(f"""
    WITH ordered AS (
        SELECT 
            map_exposure_id,
            settled_win,
            MIN(entry_received_at_utc) as entry_time
        FROM read_parquet('{pp}', union_by_name=true)
        WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
            AND (strategy_name LIKE '%winprob%gt900%' OR strategy_name LIKE '%favorite_hold_v2%')
        GROUP BY map_exposure_id, settled_win
        ORDER BY entry_time
    )
    SELECT settled_win, COUNT(*) as count
    FROM ordered
    GROUP BY settled_win
""").fetchdf()
print(d8.to_string(index=False))

result = subprocess.run(
    ["ps", "aux"], capture_output=True, text=True
)
bot_procs = [l for l in result.stdout.split('\n') if 'dota2bot' in l and 'grep' not in l]
print(f"\n=== PROCESS HEALTH: {len(bot_procs)} bot processes running ===")
for p in bot_procs:
    parts = p.split()
    pid, cpu, mem = parts[1], parts[2], parts[3]
    cmd = ' '.join(parts[10:])
    cmd = cmd.replace('/home/tstuv/dota2/.venv/bin/python -m dota2bot ', '')
    print(f"  PID {pid} | CPU {cpu}% | MEM {mem}% | {cmd}")
