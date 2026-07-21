"""Compare every strategy spec on the clean executable backtest dataset.

`active_strategy_backtest.py` only ever backtests
`ACTIVE_MARKET_ANCHOR_SPECS[0]` (the single confirmatory strategy). This
extends the same tested code path -- `strategy_filter_mask`,
`add_rule_scores`/`add_model_scores`, first-signal-per-map dedup, 0/1c/2c
settlement PnL -- to every spec in `PAPER_DECISION_SPECS`, so all 10
strategies (confirmatory, shadows, benchmark, control) can be compared
side by side on real book data.

Only the clean executable backtest dataset (real Polymarket book data) is
used for PnL. Per HISTORICAL_KILL_MOMENTUM_VERDICT.md, the pattern-discovery
dataset has no book data and the exact-100s historical join is VOID -- neither
is used here for any PnL claim.

Usage:
    PYTHONPATH=. .venv/bin/python research/compare_all_strategy_specs.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from dota2bot.paper_strategy_logger import (
    DEFAULT_ELIGIBILITY_MODE,
    EXECUTABLE_BACKTEST_PATH,
    add_model_scores,
    add_rule_scores,
    prepare_paper_feature_frame,
    strategy_filter_mask,
    train_paper_model_bundle,
)
from dota2bot.strategy_contract import PAPER_DECISION_SPECS, PAPER_MARKET_ANCHOR_SPECS


def _add_map_exposure_id(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    out["map_exposure_id"] = (
        out["match_id"].astype(str) + "::" + out["current_game_number"].astype(str)
    )
    return out


def backtest_spec(scored: pd.DataFrame, spec: Any) -> dict[str, Any]:
    tradable = scored["tradable_research"].fillna(False).astype(bool)
    mask = tradable & strategy_filter_mask(scored, spec)
    if spec.score_kind == "rule_binary":
        mask &= scored["edge"] >= 1.0
    else:
        mask &= scored["edge"] >= spec.entry_threshold

    signal = scored[mask].copy()
    if not signal.empty:
        signal = _add_map_exposure_id(signal)
        signal = signal.sort_values(["map_exposure_id", "received_at_ns"])
        trades = signal.drop_duplicates(["map_exposure_id"], keep="first").reset_index(drop=True)
    else:
        trades = signal

    settled = trades[trades["settled_win"].notna()].copy() if "settled_win" in trades.columns else trades.iloc[0:0].copy()
    ask = pd.to_numeric(settled["book_best_ask"], errors="coerce") if "book_best_ask" in settled.columns else pd.Series(dtype=float)
    win = settled["settled_win"].fillna(False).astype(bool) if "settled_win" in settled.columns else pd.Series(dtype=bool)

    pnl = pd.Series([1.0 - p if w else -p for p, w in zip(ask, win)], index=settled.index, dtype=float)
    pnl_1c = pd.Series([1.0 - (p + 0.01) if w else -(p + 0.01) for p, w in zip(ask, win)], index=settled.index, dtype=float)
    pnl_2c = pd.Series([1.0 - (p + 0.02) if w else -(p + 0.02) for p, w in zip(ask, win)], index=settled.index, dtype=float)

    return {
        "strategy_name": spec.strategy_name,
        "candidate_group": spec.candidate_group,
        "model_name": spec.model_name,
        "raw_signal_rows": int(len(signal)),
        "trades": int(len(trades)),
        "settled_trades": int(len(settled)),
        "matches": int(settled["match_id"].nunique()) if not settled.empty else 0,
        "win_rate": float(win.mean()) if len(settled) else None,
        "avg_ask": float(ask.mean()) if len(settled) else None,
        "pnl": float(pnl.sum()) if len(settled) else 0.0,
        "pnl_1c": float(pnl_1c.sum()) if len(settled) else 0.0,
        "pnl_2c": float(pnl_2c.sum()) if len(settled) else 0.0,
    }


def run(executable_path: Path = EXECUTABLE_BACKTEST_PATH) -> list[dict[str, Any]]:
    rows = pd.read_parquet(executable_path)
    featured = prepare_paper_feature_frame(rows, eligibility_mode=DEFAULT_ELIGIBILITY_MODE)

    bundle = train_paper_model_bundle(executable_path=executable_path, specs=list(PAPER_MARKET_ANCHOR_SPECS))

    results = []
    for spec in PAPER_DECISION_SPECS:
        if spec.score_kind == "rule_binary":
            scored = add_rule_scores(featured, spec)
        else:
            model, features = bundle.models[spec.model_name]
            work = featured.copy()
            for col in features:
                if col not in work.columns:
                    work[col] = pd.NA
            scored = add_model_scores(work, model, features, score_kind=bundle.score_kinds.get(spec.model_name, spec.score_kind))
        results.append(backtest_spec(scored, spec))
    return results


def format_table(results: list[dict[str, Any]]) -> str:
    lines = [
        "| strategy | group | trades | matches | win | avg ask | pnl | pnl 1c | pnl 2c |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in sorted(results, key=lambda r: r["pnl_2c"], reverse=True):
        win = f"{r['win_rate']*100:.1f}%" if r["win_rate"] is not None else "n/a"
        ask = f"{r['avg_ask']:.3f}" if r["avg_ask"] is not None else "n/a"
        lines.append(
            f"| {r['strategy_name']} | {r['candidate_group']} | {r['settled_trades']} | {r['matches']} | "
            f"{win} | {ask} | {r['pnl']:+.2f} | {r['pnl_1c']:+.2f} | {r['pnl_2c']:+.2f} |"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    results = run()
    print(format_table(results))
    print()
    print(json.dumps(results, indent=2))
