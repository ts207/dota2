"""Immutable historical-promotion and development walk-forward harness."""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .active_strategy_backtest import _add_map_exposure_id
from .paper_strategy_logger import (
    HISTORICAL_RESEARCH_ELIGIBILITY_MODE,
    score_paper_decisions,
    train_paper_model_bundle,
)
from .strategy_contract import PAPER_MARKET_ANCHOR_SPECS, PAPER_RULE_SPECS


MANIFEST_VERSION = "research_tiers_v1"
ASSESSMENT_VERSION = "historical_promotion_assessment_v1"
WALK_FORWARD_VERSION = "development_walk_forward_v1"
CONFIRMATORY_STRATEGY = "paper_gettoplive_kill_mom_favorite_hold_v2"
MIN_EXPOSURES = 100
MAX_TOP_LEAGUE_PROFIT_SHARE = 0.25
MAX_DRAWDOWN_UNITS = 10.0
MIN_DISPLAYED_ASK_SIZE = 1.0
BOOTSTRAP_SAMPLES = 2000
BOOTSTRAP_SEED = 20260721


def build_research_manifest(executable_path: Path) -> dict[str, Any]:
    """Create immutable complete-match chronological tiers.

    Reading IDs and timestamps is allowed here because it cannot reveal
    outcomes. Downstream assessment functions load rows only for the tier they
    are authorized to score.
    """
    metadata = pd.read_parquet(
        executable_path,
        columns=["match_id", "received_at_ns"],
    )
    metadata["match_id"] = metadata["match_id"].astype(str)
    metadata["received_at_ns"] = pd.to_numeric(
        metadata["received_at_ns"],
        errors="coerce",
    )
    ordered = (
        metadata.groupby("match_id", as_index=False)["received_at_ns"]
        .min()
        .sort_values(["received_at_ns", "match_id"], kind="stable")
    )
    match_ids = ordered["match_id"].tolist()
    development_end = int(len(match_ids) * 0.60)
    validation_end = int(len(match_ids) * 0.80)
    tiers = {
        "development": match_ids[:development_end],
        "validation": match_ids[development_end:validation_end],
        "lockbox": match_ids[validation_end:],
    }
    return {
        "manifest_version": MANIFEST_VERSION,
        "source_path": str(executable_path),
        "source_sha256": _sha256_file(executable_path),
        "match_count": len(match_ids),
        "split_policy": "complete_match_chronological_60_20_20",
        "tiers": tiers,
        "tier_hashes": {
            name: _sha256_json(ids)
            for name, ids in tiers.items()
        },
    }


def run_historical_assessment(
    *,
    executable_path: Path,
    manifest_path: Path,
    result_path: Path,
    report_path: Path,
    reuse_frozen: bool = True,
) -> dict[str, Any]:
    manifest = _load_or_create_manifest(executable_path, manifest_path)
    code_hash = _sha256_file(Path(__file__))
    if reuse_frozen and result_path.exists():
        frozen = json.loads(result_path.read_text(encoding="utf-8"))
        if (
            frozen.get("source_sha256") == manifest["source_sha256"]
            and frozen.get("research_code_sha256") == code_hash
        ):
            return frozen

    development = _load_match_rows(
        executable_path,
        manifest["tiers"]["development"],
    )
    validation = _load_match_rows(
        executable_path,
        manifest["tiers"]["validation"],
    )
    decisions = _score_tier(development, validation)
    trades = collapse_signal_exposures(decisions)
    summaries = summarize_strategies(trades)
    promoted = [
        row["strategy"]
        for row in summaries
        if row["selectable"] and row["passes_all_gates"]
    ]

    # The lockbox is deliberately not loaded unless validation passes.
    lockbox_opened = bool(promoted)
    lockbox_summaries: list[dict[str, Any]] | None = None
    if lockbox_opened:
        lockbox = _load_match_rows(
            executable_path,
            manifest["tiers"]["lockbox"],
        )
        lockbox_decisions = _score_tier(development, lockbox)
        lockbox_summaries = summarize_strategies(
            collapse_signal_exposures(lockbox_decisions)
        )

    result = {
        "assessment_version": ASSESSMENT_VERSION,
        "status": (
            "HISTORICAL_CANDIDATE"
            if promoted
            else "NO_HISTORICAL_CANDIDATE"
        ),
        "source_sha256": manifest["source_sha256"],
        "manifest_sha256": _sha256_json(manifest),
        "research_code_sha256": code_hash,
        "source_commit": _git_commit(),
        "development_matches": len(manifest["tiers"]["development"]),
        "validation_matches": len(manifest["tiers"]["validation"]),
        "lockbox_matches": len(manifest["tiers"]["lockbox"]),
        "validation_strategies": summaries,
        "promoted_from_validation": promoted,
        "lockbox_opened": lockbox_opened,
        "lockbox_strategies": lockbox_summaries,
    }
    result["result_sha256"] = _sha256_json(result)
    _write_json(result_path, result)
    _write_text(report_path, render_historical_report(result))
    return result


def run_development_walk_forward(
    *,
    executable_path: Path,
    manifest_path: Path,
    result_path: Path,
    report_path: Path,
    reuse_frozen: bool = True,
) -> dict[str, Any]:
    manifest = _load_or_create_manifest(executable_path, manifest_path)
    code_hash = _sha256_file(Path(__file__))
    if reuse_frozen and result_path.exists():
        frozen = json.loads(result_path.read_text(encoding="utf-8"))
        if (
            frozen.get("source_sha256") == manifest["source_sha256"]
            and frozen.get("research_code_sha256") == code_hash
        ):
            return frozen

    # One filtered read is the isolation boundary. Validation and lockbox rows
    # are never present in the walk-forward frame.
    development_ids = manifest["tiers"]["development"]
    development = _load_match_rows(executable_path, development_ids)
    initial = 40
    if len(development_ids) <= initial:
        raise ValueError("development tier is too small for a 40-match warmup")
    blocks = [
        list(block)
        for block in np.array_split(
            np.asarray(development_ids[initial:], dtype=object),
            4,
        )
        if len(block)
    ]
    future_trades: list[pd.DataFrame] = []
    folds: list[dict[str, Any]] = []
    train_end = initial
    for fold_number, block_ids in enumerate(blocks, start=1):
        train_ids = development_ids[:train_end]
        train_rows = development[
            development["match_id"].astype(str).isin(train_ids)
        ].copy()
        future_rows = development[
            development["match_id"].astype(str).isin(block_ids)
        ].copy()
        decisions = _score_tier(train_rows, future_rows)
        trades = collapse_signal_exposures(decisions)
        trades["fold"] = fold_number
        future_trades.append(trades)
        folds.append(
            {
                "fold": fold_number,
                "training_matches": len(train_ids),
                "future_matches": len(block_ids),
                "future_match_ids_sha256": _sha256_json(block_ids),
            }
        )
        train_end += len(block_ids)

    combined = (
        pd.concat(future_trades, ignore_index=True)
        if future_trades
        else pd.DataFrame()
    )
    summaries = summarize_strategies(combined)
    by_fold = summarize_by_fold(combined)
    passing = [
        row["strategy"]
        for row in summaries
        if row["selectable"]
        and row["passes_all_gates"]
        and _positive_in_every_fold(row["strategy"], by_fold)
    ]
    result = {
        "assessment_version": WALK_FORWARD_VERSION,
        "status": (
            "DEVELOPMENT_CANDIDATE"
            if passing
            else "NO_DEVELOPMENT_CANDIDATE"
        ),
        "source_sha256": manifest["source_sha256"],
        "manifest_sha256": _sha256_json(manifest),
        "research_code_sha256": code_hash,
        "source_commit": _git_commit(),
        "development_matches_loaded": len(development_ids),
        "validation_matches_loaded": 0,
        "lockbox_matches_loaded": 0,
        "initial_training_matches": initial,
        "folds": folds,
        "strategies": summaries,
        "by_fold": by_fold,
        "passing_candidates": passing,
    }
    result["result_sha256"] = _sha256_json(result)
    _write_json(result_path, result)
    _write_text(report_path, render_walk_forward_report(result))
    return result


def collapse_signal_exposures(decisions: pd.DataFrame) -> pd.DataFrame:
    if decisions.empty:
        return decisions.copy()
    signal = decisions[
        decisions["signal"].fillna(False).astype(bool)
    ].copy()
    if signal.empty:
        return signal
    signal = _add_map_exposure_id(signal)
    signal = signal.sort_values(
        ["strategy_name", "map_exposure_id", "received_at_ns", "side"],
        kind="stable",
    )
    # Opposite sides and repeated snapshots are one real map exposure.
    return signal.drop_duplicates(
        ["strategy_name", "map_exposure_id"],
        keep="first",
    ).reset_index(drop=True)


def summarize_strategies(trades: pd.DataFrame) -> list[dict[str, Any]]:
    specs = {
        spec.strategy_name: spec
        for spec in (*PAPER_MARKET_ANCHOR_SPECS, *PAPER_RULE_SPECS)
    }
    names = sorted(specs)
    rows = [
        _strategy_summary(
            trades[trades["strategy_name"].eq(name)]
            if not trades.empty and "strategy_name" in trades.columns
            else pd.DataFrame(),
            name,
            selectable=bool(specs[name].deterministic_rule)
            and specs[name].execution_role in {"confirmatory", "shadow"},
            execution_role=specs[name].execution_role,
        )
        for name in names
    ]
    rows.append(
        {
            "strategy": "no_trade",
            "execution_role": "control",
            "selectable": False,
            "exposures": 0,
            "pnl_2c": 0.0,
            "pnl_3c": 0.0,
            "passes_all_gates": False,
            "failed_gates": ["control_baseline"],
        }
    )
    return rows


def summarize_by_fold(trades: pd.DataFrame) -> list[dict[str, Any]]:
    if trades.empty or "fold" not in trades.columns:
        return []
    rows: list[dict[str, Any]] = []
    for (strategy, fold), group in trades.groupby(
        ["strategy_name", "fold"],
        sort=True,
    ):
        rows.append(
            {
                "strategy": strategy,
                "fold": int(fold),
                "exposures": int(len(group)),
                "pnl_2c": float(_pnl(group, 0.02).sum()),
            }
        )
    return rows


def render_historical_report(result: dict[str, Any]) -> str:
    lines = [
        "# Historical Promotion Assessment v1",
        "",
        f"Status: **{result['status']}**",
        "",
        (
            f"Chronological tiers: {result['development_matches']} development, "
            f"{result['validation_matches']} validation, "
            f"{result['lockbox_matches']} lockbox matches."
        ),
        f"Lockbox opened: **{str(result['lockbox_opened']).lower()}**",
        "",
        "| strategy | role | selectable | exposures | P&L 2¢ | lower mean | top league | passes |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in result["validation_strategies"]:
        lines.append(
            f"| {row['strategy']} | {row['execution_role']} | "
            f"{str(row['selectable']).lower()} | {row['exposures']} | "
            f"{row['pnl_2c']:+.2f} | {_fmt(row.get('bootstrap_lower_mean_2c'))} | "
            f"{_pct(row.get('top_league_profit_share'))} | "
            f"{str(row['passes_all_gates']).lower()} |"
        )
    lines.extend(
        [
            "",
            "A validation failure does not open the lockbox and cannot start a "
            "confirmatory forward epoch.",
            "",
            f"Source SHA-256: `{result['source_sha256']}`",
            f"Research code SHA-256: `{result['research_code_sha256']}`",
            f"Result SHA-256: `{result['result_sha256']}`",
        ]
    )
    return "\n".join(lines) + "\n"


def render_walk_forward_report(result: dict[str, Any]) -> str:
    lines = [
        "# Development Walk-Forward v1",
        "",
        f"Status: **{result['status']}**",
        "",
        (
            f"Loaded {result['development_matches_loaded']} development matches; "
            "loaded 0 validation and 0 lockbox matches."
        ),
        (
            f"Used {result['initial_training_matches']} initial matches and "
            f"{len(result['folds'])} expanding future blocks."
        ),
        "",
        "| strategy | selectable | exposures | P&L 2¢ | passes |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for row in result["strategies"]:
        lines.append(
            f"| {row['strategy']} | {str(row['selectable']).lower()} | "
            f"{row['exposures']} | {row['pnl_2c']:+.2f} | "
            f"{str(row['passes_all_gates']).lower()} |"
        )
    lines.extend(
        [
            "",
            f"Source SHA-256: `{result['source_sha256']}`",
            f"Research code SHA-256: `{result['research_code_sha256']}`",
            f"Result SHA-256: `{result['result_sha256']}`",
        ]
    )
    return "\n".join(lines) + "\n"


def _score_tier(training: pd.DataFrame, scoring: pd.DataFrame) -> pd.DataFrame:
    with tempfile.TemporaryDirectory(prefix="dota2-research-") as directory:
        training_path = Path(directory) / "training.parquet"
        training.to_parquet(training_path, index=False)
        bundle = train_paper_model_bundle(
            executable_path=training_path,
            specs=list(PAPER_MARKET_ANCHOR_SPECS),
        )
    return score_paper_decisions(
        scoring,
        bundle,
        eligibility_mode=HISTORICAL_RESEARCH_ELIGIBILITY_MODE,
    )


def _strategy_summary(
    trades: pd.DataFrame,
    strategy: str,
    *,
    selectable: bool,
    execution_role: str,
) -> dict[str, Any]:
    settled = (
        trades[trades["settled_win"].notna()].copy()
        if not trades.empty and "settled_win" in trades.columns
        else pd.DataFrame()
    )
    pnl_2c = _pnl(settled, 0.02)
    pnl_3c = _pnl(settled, 0.03)
    lower = _cluster_bootstrap_lower_mean(settled, pnl_2c)
    top_share, without_best = _league_concentration(settled, pnl_2c)
    max_drawdown = _max_drawdown(settled, pnl_2c)
    liquidity_ok = bool(
        not settled.empty
        and pd.to_numeric(
            settled.get("book_ask_size"),
            errors="coerce",
        ).ge(MIN_DISPLAYED_ASK_SIZE).all()
    )
    gate_values = {
        "minimum_exposures": len(settled) >= MIN_EXPOSURES,
        "positive_pnl_2c": float(pnl_2c.sum()) > 0,
        "positive_pnl_3c": float(pnl_3c.sum()) > 0,
        "positive_bootstrap_lower_mean": lower is not None and lower > 0,
        "top_league_profit_share": top_share is not None
        and top_share <= MAX_TOP_LEAGUE_PROFIT_SHARE,
        "positive_without_best_league": without_best is not None
        and without_best > 0,
        "drawdown_within_budget": max_drawdown <= MAX_DRAWDOWN_UNITS,
        "displayed_liquidity": liquidity_ok,
    }
    return {
        "strategy": strategy,
        "execution_role": execution_role,
        "selectable": selectable,
        "exposures": int(len(settled)),
        "matches": int(settled["match_id"].nunique())
        if not settled.empty
        else 0,
        "win_rate": float(settled["settled_win"].astype(bool).mean())
        if not settled.empty
        else None,
        "avg_ask": float(pd.to_numeric(settled["ask"], errors="coerce").mean())
        if not settled.empty
        else None,
        "pnl_2c": float(pnl_2c.sum()),
        "pnl_3c": float(pnl_3c.sum()),
        "bootstrap_lower_mean_2c": lower,
        "top_league_profit_share": top_share,
        "pnl_without_best_league_2c": without_best,
        "max_drawdown_2c": max_drawdown,
        "liquidity_ok": liquidity_ok,
        "passes_all_gates": selectable and all(gate_values.values()),
        "failed_gates": [
            name for name, passed in gate_values.items() if not passed
        ]
        + ([] if selectable else ["not_selectable"]),
    }


def _pnl(frame: pd.DataFrame, slippage: float) -> pd.Series:
    if frame.empty:
        return pd.Series(dtype=float)
    ask = pd.to_numeric(frame["ask"], errors="coerce")
    win = frame["settled_win"].astype(bool)
    return pd.Series(
        np.where(win, 1.0 - ask - slippage, -(ask + slippage)),
        index=frame.index,
        dtype=float,
    )


def _cluster_bootstrap_lower_mean(
    frame: pd.DataFrame,
    pnl: pd.Series,
) -> float | None:
    if frame.empty:
        return None
    cluster = (
        pd.DataFrame(
            {
                "match_id": frame["match_id"].astype(str),
                "pnl": pnl,
            }
        )
        .groupby("match_id", sort=True)["pnl"]
        .sum()
        .to_numpy(dtype=float)
    )
    if not len(cluster):
        return None
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    sampled = rng.choice(
        cluster,
        size=(BOOTSTRAP_SAMPLES, len(cluster)),
        replace=True,
    )
    return float(np.quantile(sampled.mean(axis=1), 0.025))


def _league_concentration(
    frame: pd.DataFrame,
    pnl: pd.Series,
) -> tuple[float | None, float | None]:
    if frame.empty:
        return None, None
    league = (
        pd.DataFrame(
            {
                "league_id": frame["league_id"].astype(str),
                "pnl": pnl,
            }
        )
        .groupby("league_id", sort=True)["pnl"]
        .sum()
    )
    positive = league[league > 0]
    top_share = (
        float(positive.max() / positive.sum())
        if not positive.empty and positive.sum() > 0
        else None
    )
    best = league.idxmax()
    return top_share, float(league.drop(index=best).sum())


def _max_drawdown(frame: pd.DataFrame, pnl: pd.Series) -> float:
    if frame.empty:
        return 0.0
    ordered = pd.DataFrame(
        {
            "received_at_ns": pd.to_numeric(
                frame["received_at_ns"],
                errors="coerce",
            ),
            "pnl": pnl,
        }
    ).sort_values("received_at_ns", kind="stable")
    cumulative = ordered["pnl"].cumsum()
    drawdown = cumulative.cummax() - cumulative
    return float(drawdown.max()) if not drawdown.empty else 0.0


def _positive_in_every_fold(
    strategy: str,
    by_fold: list[dict[str, Any]],
) -> bool:
    rows = [row for row in by_fold if row["strategy"] == strategy]
    return bool(rows) and all(row["pnl_2c"] > 0 for row in rows)


def _load_or_create_manifest(
    executable_path: Path,
    manifest_path: Path,
) -> dict[str, Any]:
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("source_sha256") != _sha256_file(executable_path):
            raise ValueError("research manifest source hash does not match dataset")
        return manifest
    manifest = build_research_manifest(executable_path)
    _write_json(manifest_path, manifest)
    return manifest


def _load_match_rows(path: Path, match_ids: list[str]) -> pd.DataFrame:
    if not match_ids:
        return pd.DataFrame()
    return pd.read_parquet(
        path,
        filters=[("match_id", "in", [str(value) for value in match_ids])],
    )


def _write_json(path: Path, value: dict[str, Any]) -> None:
    _write_text(path, json.dumps(value, indent=2, sort_keys=True) + "\n")


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_json(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _git_commit() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _fmt(value: float | None) -> str:
    return "n/a" if value is None else f"{value:+.3f}"


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"
