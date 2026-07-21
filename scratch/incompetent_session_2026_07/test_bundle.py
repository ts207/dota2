import pickle
with open("models/market_anchor/winprob_evfilter_paper_v1_mapequiv_ask20_50_e05_gt900_mom100nonneg/model_bundle.pkl", "rb") as fh:
    bundle = pickle.load(fh)
print([s.strategy_name for s in bundle.specs])
