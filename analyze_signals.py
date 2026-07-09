import pandas as pd
import glob
import os

files = glob.glob('logs/live_side_snapshots/*.parquet')
if not files:
    print("No parquet files found")
    exit()

files = sorted(files, key=os.path.getmtime)
df = pd.concat([pd.read_parquet(f) for f in files[-2:]])

signals = df.sort_values('received_at_ns', ascending=False)
columns = ['received_at_utc', 'match_id', 'game_time_sec', 'side', 'book_best_ask', 'book_best_bid', 'net_worth_diff', 'source_update_age_sec']
signals = signals[columns].head(20)

print("### Recent Live Side Snapshots (Delays)")
print(signals.to_string(index=False))
