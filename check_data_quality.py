import pandas as pd
from pathlib import Path
import json

def check_data_quality():
    logs_root = Path("logs")
    decisions_path = logs_root / "paper_validation_settled_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg" / "latest.parquet"
    
    if not decisions_path.exists():
        print("Error: latest.parquet not found")
        return
        
    print(f"Loading {decisions_path}...")
    df = pd.read_parquet(decisions_path)
    
    print("\n--- Data Quality Report ---")
    print(f"Total Rows: {len(df)}")
    print(f"Total Columns: {len(df.columns)}")
    
    # Check for critical columns
    critical_cols = ["match_id", "market_id", "token_id", "received_at_ns", "settled_win", "signal", "ask", "paper_pnl_per_share"]
    missing_cols = [c for c in critical_cols if c not in df.columns]
    if missing_cols:
        print(f"CRITICAL ERROR: Missing columns: {missing_cols}")
    else:
        print("All critical columns present.")
        
    # Check for nulls in critical columns
    print("\nNull Counts in Critical Columns:")
    for c in critical_cols:
        if c in df.columns:
            nulls = df[c].isna().sum()
            print(f"  {c}: {nulls} nulls ({nulls/len(df)*100:.2f}%)")
            
    # Check for unexpected data types
    print("\nData Types:")
    print(df[critical_cols].dtypes if not missing_cols else "Skipped")
    
    # Check if there are any duplicate rows
    dupes = df.duplicated(["match_id", "market_id", "token_id", "received_at_ns"]).sum()
    print(f"\nDuplicate Rows (based on identity cols): {dupes}")

if __name__ == "__main__":
    check_data_quality()
