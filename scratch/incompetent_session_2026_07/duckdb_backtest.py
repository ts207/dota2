import duckdb

con = duckdb.connect()

# Load the historical dataset
data_glob = 'datasets/clean_executable_backtest_dataset/*.parquet'

# Let's write a query to emulate the AI (Primary) and Rule (v2) strategies

query = f"""
WITH base AS (
    SELECT 
        match_id,
        current_game_number,
        received_at_ns,
        side,
        book_best_ask as ask,
        game_time_sec,
        confidence,
        settled_win,
        -- Emulate AI logic
        -- Note: We don't have the AI model predictions in the clean dataset,
        -- we need the model's output!
        -- The model predictions are in market_anchor_model_predictions.zip?
        1 as dummy
    FROM read_parquet('{data_glob}')
)
SELECT COUNT(*) FROM base
"""
print(con.execute(query).fetchdf())
