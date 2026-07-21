import duckdb
import pandas as pd

con = duckdb.connect()
pp = "logs/paper_positions/*.parquet"

print("=== KELLY VS FLAT: TRADE-BY-TRADE DETAIL ===")
d = con.execute(f"""
    WITH base_positions AS (
        SELECT 
            map_exposure_id,
            CASE WHEN strategy_name LIKE '%winprob%' THEN 'AI' ELSE 'Rule' END as strategy,
            CAST(entry_ask AS DOUBLE) as ask,
            CAST(fair_prob AS DOUBLE) as fair_prob,
            CAST(settled_win AS INT) as won
        FROM read_parquet('{pp}', union_by_name=true)
        WHERE blocked_reason IS NULL AND shares > 0 AND settled_win IS NOT NULL
            AND (strategy_name LIKE '%winprob%gt900%' OR strategy_name LIKE '%favorite_hold_v2%')
    ),
    enriched AS (
        SELECT 
            map_exposure_id,
            strategy,
            ask,
            won,
            COALESCE(fair_prob, 0.68) as p,
            ask + 0.02 as C
        FROM base_positions
    ),
    kelly_calc AS (
        SELECT 
            *,
            ROUND(p - C, 4) as edge,
            -- Kelly fraction: f = (p - C) / (1 - C)
            -- Cap at max 10% of bankroll per trade
            ROUND(LEAST(GREATEST((p - C) / (1 - C), 0.0) * 0.25, 0.10) * 100, 2) as kelly_pct
        FROM enriched
    )
    SELECT 
        map_exposure_id,
        strategy,
        ROUND(ask, 2) as ask,
        ROUND(p, 2) as p,
        edge,
        won,
        ROUND(CASE WHEN won = 1 THEN 1 - C ELSE -C END, 2) as flat_pnl,
        kelly_pct,
        ROUND(
            CASE WHEN won = 1 THEN (kelly_pct) * ((1 - C) / C)
                 ELSE -(kelly_pct)
            END
        , 2) as kelly_pnl
    FROM kelly_calc
    ORDER BY kelly_pnl DESC
""").fetchdf()

print("Top 5 Best Kelly Trades:")
print(d.head(5).to_string(index=False))
print("\nTop 5 Worst Kelly Trades:")
print(d.tail(5).to_string(index=False))

print("\n=== AGGREGATE STATS ===")
print(f"Max Kelly Bet: {d['kelly_pct'].max()}% of bankroll")
print(f"Avg Kelly Bet: {d['kelly_pct'].mean():.2f}% of bankroll")
print(f"Number of trades capped at 10% max: {len(d[d['kelly_pct'] == 10.0])}")
print(f"Median PnL per winning trade: ${d[d['won'] == 1]['kelly_pnl'].median():.2f}")
print(f"Median Loss per losing trade: ${d[d['won'] == 0]['kelly_pnl'].median():.2f}")

# How much did the top 3 trades contribute to the total $58 Kelly PnL?
top_3_pnl = d['kelly_pnl'].nlargest(3).sum()
total_pnl = d['kelly_pnl'].sum()
print(f"\nTop 3 Trades Total PnL: ${top_3_pnl:.2f} ({(top_3_pnl / total_pnl * 100):.1f}% of total profit)")

