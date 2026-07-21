import duckdb

con = duckdb.connect()

print("--- AI STRATEGY (walk_forward_model_trades.csv) ---")
try:
    d1 = con.execute("""
        SELECT 
            COUNT(DISTINCT match_id) as matches_traded,
            COUNT(*) as total_trades,
            SUM(CASE WHEN win = 1 THEN 1 ELSE 0 END) as wins,
            SUM(CASE WHEN win = 0 THEN 1 ELSE 0 END) as losses,
            ROUND(AVG(win), 3) as win_rate,
            ROUND(SUM(pnl_slip_2c), 2) as total_profit
        FROM read_csv_auto('walk_forward_model_trades.csv')
        WHERE model_name LIKE '%logistic_residual%' OR model_name LIKE '%logistic%'
        GROUP BY model_name
        ORDER BY total_profit DESC
        LIMIT 1
    """).fetchdf()
    print(d1.to_string(index=False))
except Exception as e:
    print("Error:", e)

print("\n--- RULE V2 STRATEGY (pattern_strategy_validation_trades.csv) ---")
try:
    d2 = con.execute("""
        SELECT 
            strategy_name,
            COUNT(DISTINCT match_id) as matches_traded,
            COUNT(*) as total_trades,
            SUM(CASE WHEN win = 1 THEN 1 ELSE 0 END) as wins,
            SUM(CASE WHEN win = 0 THEN 1 ELSE 0 END) as losses,
            ROUND(AVG(win), 3) as win_rate,
            ROUND(SUM(pnl_slip_2c), 2) as total_profit
        FROM read_csv_auto('pattern_strategy_validation_trades.csv')
        WHERE strategy_name LIKE '%favorite_hold%'
        GROUP BY strategy_name
        ORDER BY total_profit DESC
        LIMIT 1
    """).fetchdf()
    print(d2.to_string(index=False))
except Exception as e:
    print("Error:", e)

# Also let's check what backtest-active-strategy actually does
import subprocess
try:
    out = subprocess.check_output([".venv/bin/python", "-m", "dota2bot", "backtest-active-strategy", "--no-live"], text=True)
    print("\n--- BACKTEST SCRIPT ---")
    print(out)
except Exception as e:
    print("Backtest failed:", e)

