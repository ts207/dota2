import pandas as pd
from pathlib import Path

file_path = Path("/home/tstuv/dota2/logs/paper_validation_settled_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg/latest.parquet")

df = pd.read_parquet(file_path)

if not df.empty:
    df["time"] = pd.to_datetime(df["received_at_ns"].astype(float), unit="ns")
    
    unique_matches_monitored = df["match_id"].nunique()
    total_evaluations = len(df)
    start_time = df["time"].min()
    end_time = df["time"].max()
    duration = end_time - start_time
    
    signals = df[df["signal"] == True]
    unique_matches_traded = signals["match_id"].nunique() if not signals.empty else 0
    
    print(f"Total Matches Monitored: {unique_matches_monitored}")
    print(f"Total Matches Traded: {unique_matches_traded}")
    print(f"Total Snapshots Evaluated: {total_evaluations}")
    print(f"First Snapshot: {start_time}")
    print(f"Last Snapshot: {end_time}")
    print(f"Duration: {duration}")
    print(f"First Trade: {start_time}")
    print(f"Last Trade: {end_time}")
    print(f"Duration: {duration}")
else:
    print("No signals found.")
