import pandas as pd
from pathlib import Path

logs_root = Path("/home/tstuv/dota2/logs")
positions_path = logs_root / "paper_positions"

if not positions_path.exists():
    print("No positions logged yet!")
else:
    try:
        df = pd.read_parquet(positions_path)
        print(f"Total positions recorded: {len(df)}")
        if len(df) > 0:
            df["time"] = pd.to_datetime(df["entry_received_at_ns"], unit="ns")
            print(f"Latest trade: {df['time'].max()}")
            print(f"Earliest trade: {df['time'].min()}")
            
            # Simple PnL metric if outcomes are settled
            if "pnl_slip_1c" in df.columns:
                settled = df.dropna(subset=["pnl_slip_1c"])
                print(f"Settled trades: {len(settled)}")
                if len(settled) > 0:
                    total_pnl = settled["pnl_slip_1c"].sum()
                    print(f"Total PnL (1c slip): {total_pnl:.2f}")
    except Exception as e:
        print("Error reading parquet:", e)
