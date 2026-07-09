import pandas as pd
import glob
df = pd.concat([pd.read_parquet(f) for f in glob.glob("logs/paper_validation_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg/*.parquet")])
print(df['strategy_name'].value_counts())
