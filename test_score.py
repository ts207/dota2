import pandas as pd
from dota2bot.paper_strategy_logger import score_paper_decisions, load_paper_model_bundle, DEFAULT_MODEL_ARTIFACT_DIR
df = pd.read_parquet("logs/live_side_snapshots/part-compacted-1782673261601270700.parquet").head(100)
bundle = load_paper_model_bundle(artifact_dir=DEFAULT_MODEL_ARTIFACT_DIR)
decisions = score_paper_decisions(df, bundle)
print(decisions['strategy_name'].value_counts())
