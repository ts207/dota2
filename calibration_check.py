import duckdb

con = duckdb.connect()

sd = "logs/paper_validation_settled_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg/latest.parquet"

# 1. Calibration of fair_prob (Primary AI model) across all raw rows
print("=== MODEL CALIBRATION: fair_prob vs ACTUAL WIN RATE ===")
d1 = con.execute(f"""
    SELECT 
        ROUND(fair_prob / 0.05) * 0.05 as prob_bucket,
        COUNT(*) as samples,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as actual_win_rate,
        ROUND(AVG(fair_prob), 4) as avg_fair_prob,
        ROUND(AVG(CAST(settled_win AS DOUBLE)) - AVG(fair_prob), 4) as calibration_error
    FROM read_parquet('{sd}')
    WHERE strategy_name LIKE '%winprob%' AND settled_win IS NOT NULL
        AND fair_prob IS NOT NULL
    GROUP BY 1
    ORDER BY prob_bucket
""").fetchdf()
print(d1.to_string(index=False))

# 2. Are the high edge trades actually winning more?
print("\n=== IS EDGE PREDICTIVE? (Edge buckets vs actual PnL & Win Rate) ===")
d2 = con.execute(f"""
    SELECT 
        CASE
            WHEN edge < -0.20 THEN '< -20%'
            WHEN edge < -0.10 THEN '-20% to -10%'
            WHEN edge < 0.00 THEN '-10% to 0%'
            WHEN edge < 0.05 THEN '0% to 5%'
            WHEN edge < 0.10 THEN '5% to 10%'
            WHEN edge < 0.20 THEN '10% to 20%'
            ELSE '> 20%'
        END as edge_bucket,
        MIN(edge) as sort_key,
        COUNT(*) as samples,
        ROUND(AVG(CAST(settled_win AS DOUBLE)), 4) as actual_win_rate,
        ROUND(AVG(ask), 4) as avg_ask,
        -- Simulate PnL of taking every trade in this bucket
        ROUND(AVG(
            CASE WHEN CAST(settled_win AS INT) = 1 THEN 1.0 - (ask + 0.02) ELSE -(ask + 0.02) END
        ), 4) as avg_pnl_per_trade
    FROM read_parquet('{sd}')
    WHERE strategy_name LIKE '%winprob%' AND settled_win IS NOT NULL
        AND ask IS NOT NULL AND edge IS NOT NULL
    GROUP BY 1
    ORDER BY sort_key
""").fetchdf()
print(d2.drop(columns=['sort_key']).to_string(index=False))

# 3. Overall Brier Score (mean squared error of probability predictions)
# Lower is better. 0.25 is random guessing (0.5^2). 0.0 is perfect.
print("\n=== BRIER SCORE (Probability Accuracy) ===")
d3 = con.execute(f"""
    SELECT 
        COUNT(*) as total_predictions,
        ROUND(AVG(POWER(fair_prob - CAST(settled_win AS DOUBLE), 2)), 4) as brier_score,
        ROUND(AVG(POWER(0.5 - CAST(settled_win AS DOUBLE), 2)), 4) as random_brier_score
    FROM read_parquet('{sd}')
    WHERE strategy_name LIKE '%winprob%' AND settled_win IS NOT NULL
        AND fair_prob IS NOT NULL
""").fetchdf()
print(d3.to_string(index=False))

