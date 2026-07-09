import duckdb

con = duckdb.connect()

pp = "logs/paper_positions/*.parquet"

# Simulation parameters
bankroll = 100.0  # Starting bankroll in units/dollars
kelly_fraction = 0.25  # Quarter Kelly (safer, standard practice)

print(f"=== KELLY SIZING SIMULATION (Quarter Kelly on $100 Bankroll) ===")

d = con.execute(f"""
    WITH base_positions AS (
        SELECT 
            map_exposure_id,
            strategy_name,
            entry_received_at_utc as entry_time,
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
            strategy_name,
            entry_time,
            ask,
            won,
            -- For Rule v2, we assume a conservative empirical fair_prob of 68%
            COALESCE(fair_prob, 0.68) as p,
            ask + 0.02 as C  -- Cost basis including 2c slip
        FROM base_positions
    ),
    kelly_calc AS (
        SELECT 
            *,
            p - C as edge,
            -- Kelly fraction: f = (p - C) / (1 - C)
            -- Cap at 0 if edge is negative, cap at max 10% of bankroll per trade
            LEAST(GREATEST((p - C) / (1 - C), 0.0) * {kelly_fraction}, 0.10) as bet_pct
        FROM enriched
    )
    SELECT 
        strategy_name,
        COUNT(*) as positions,
        ROUND(AVG(bet_pct) * 100, 2) as avg_bet_pct_of_bankroll,
        ROUND(MIN(bet_pct) * 100, 2) as min_bet_pct,
        ROUND(MAX(bet_pct) * 100, 2) as max_bet_pct,
        -- Simulate PnL using a static $100 bankroll for simplicity of comparison
        ROUND(SUM(
            CASE WHEN won = 1 THEN (bet_pct * {bankroll}) * ((1 - C) / C)
                 ELSE -(bet_pct * {bankroll})
            END
        ), 2) as simulated_pnl,
        -- Old flat $1 PnL for comparison
        ROUND(SUM(
            CASE WHEN won = 1 THEN 1.0 * ((1 - C) / C)
                 ELSE -1.0
            END
        ), 2) as flat_pnl
    FROM kelly_calc
    GROUP BY strategy_name
""").fetchdf()

# The above calculates PnL as ROI on the stake amount.
# Wait, in the prediction market:
# If you bet $X, you buy X/C shares.
# If you win, you get X/C payout. Net profit = (X/C) - X = X * (1-C)/C
# If you lose, you lose $X.
# The previous flat PnL report was assuming you buy exactly 1 share.
# If you buy 1 share, it costs $C. Win profit = 1 - C. Loss = -C.
# Let's align the metrics to match: buying X dollars vs buying 1 share.

d2 = con.execute(f"""
    WITH base_positions AS (
        SELECT 
            map_exposure_id,
            strategy_name,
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
            strategy_name,
            ask,
            won,
            COALESCE(fair_prob, 0.68) as p,
            ask + 0.02 as C
        FROM base_positions
    ),
    kelly_calc AS (
        SELECT 
            *,
            p - C as edge,
            LEAST(GREATEST((p - C) / (1 - C), 0.0) * {kelly_fraction}, 0.10) as bet_pct
        FROM enriched
    )
    SELECT 
        CASE WHEN strategy_name LIKE '%winprob%' THEN 'Primary AI' ELSE 'Rule v2' END as strategy,
        COUNT(*) as positions,
        -- Flat sizing (buy 1 share)
        ROUND(SUM(C), 2) as flat_total_staked,
        ROUND(SUM(CASE WHEN won = 1 THEN 1 - C ELSE -C END), 2) as flat_pnl,
        ROUND(SUM(CASE WHEN won = 1 THEN 1 - C ELSE -C END) / SUM(C) * 100, 1) as flat_roi_pct,
        
        -- Quarter Kelly sizing (Stake = bet_pct * $100 bankroll)
        ROUND(SUM(bet_pct * {bankroll}), 2) as kelly_total_staked,
        ROUND(SUM(
            CASE WHEN won = 1 THEN (bet_pct * {bankroll}) * ((1 - C) / C)
                 ELSE -(bet_pct * {bankroll})
            END
        ), 2) as kelly_pnl,
        ROUND(SUM(
            CASE WHEN won = 1 THEN (bet_pct * {bankroll}) * ((1 - C) / C)
                 ELSE -(bet_pct * {bankroll})
            END
        ) / NULLIF(SUM(bet_pct * {bankroll}), 0) * 100, 1) as kelly_roi_pct
    FROM kelly_calc
    GROUP BY strategy
""").fetchdf()

print(d2.to_string(index=False))

# Total comparison
total = d2.sum(numeric_only=True)
total['strategy'] = 'COMBINED'

# Recalculate combined ROI properly
total['flat_roi_pct'] = round((total['flat_pnl'] / total['flat_total_staked']) * 100, 1)
total['kelly_roi_pct'] = round((total['kelly_pnl'] / total['kelly_total_staked']) * 100, 1)

print("\n=== TOTALS ===")
# Append total row to df for printing
d3 = pd.concat([d2, pd.DataFrame([total])], ignore_index=True)
print(d3[d3['strategy'] == 'COMBINED'].to_string(index=False))

