"""Dedicated promotion gates for queue-simulated maker strategies."""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


MAKER_PROMOTION_VERSION = "maker_promotion_v1"
PROMOTABLE_SCENARIOS = ("pessimistic", "base")
DIAGNOSTIC_SCENARIOS = ("optimistic",)


@dataclass(frozen=True)
class MakerPromotionPolicy:
    minimum_exposure_maps: int = 100
    minimum_filled_maps: int = 50
    minimum_leagues: int = 4
    maximum_league_profit_share: float = 0.25
    bootstrap_repetitions: int = 2000
    bootstrap_alpha: float = 0.05
    required_markout_horizons_ms: tuple[int, ...] = (1000, 5000, 30000)

    def validate(self) -> None:
        if self.minimum_exposure_maps <= 0 or self.minimum_filled_maps <= 0:
            raise ValueError("map thresholds must be positive")
        if self.minimum_leagues <= 0:
            raise ValueError("minimum_leagues must be positive")
        if not 0 < self.maximum_league_profit_share <= 1:
            raise ValueError("maximum league share must be in (0, 1]")
        if self.bootstrap_repetitions <= 0:
            raise ValueError("bootstrap_repetitions must be positive")
        if not 0 < self.bootstrap_alpha < 1:
            raise ValueError("bootstrap_alpha must be in (0, 1)")
        if not self.required_markout_horizons_ms or min(
            self.required_markout_horizons_ms
        ) <= 0:
            raise ValueError("markout horizons must be positive")


def assess_maker_candidate(
    fill_results: pd.DataFrame,
    *,
    policy: MakerPromotionPolicy = MakerPromotionPolicy(),
) -> dict[str, Any]:
    policy.validate()
    required = {
        "order_id",
        "strategy_name",
        "maker_contract_hash",
        "scenario",
        "match_id",
        "league_id",
        "side",
        "price",
        "filled_size",
        "settled_win",
    }
    _require_columns(fill_results, required, "maker fill results")
    for horizon_ms in policy.required_markout_horizons_ms:
        _require_columns(
            fill_results,
            {f"liquidation_markout_{horizon_ms}ms"},
            "maker fill results",
        )
    if fill_results.empty:
        return _empty_assessment(policy)
    strategy_names = _unique_nonempty(fill_results["strategy_name"])
    contract_hashes = _unique_nonempty(fill_results["maker_contract_hash"])
    if len(strategy_names) != 1:
        raise ValueError("maker promotion requires exactly one strategy_name")
    if len(contract_hashes) != 1:
        raise ValueError("maker promotion requires exactly one maker_contract_hash")

    frame = fill_results.copy()
    frame["_filled_size"] = pd.to_numeric(
        frame["filled_size"], errors="coerce"
    ).fillna(0.0)
    frame["_settled_bool"] = frame["settled_win"].map(_bool_or_none)
    frame["_settlement_pnl"] = frame.apply(_settlement_pnl, axis=1)
    scenario_rows: list[dict[str, Any]] = []
    for scenario in sorted(frame["scenario"].dropna().astype(str).unique()):
        scenario_frame = frame[frame["scenario"].astype(str).eq(scenario)].copy()
        scenario_rows.append(_assess_scenario(scenario_frame, scenario, policy))
    by_scenario = {row["scenario"]: row for row in scenario_rows}
    missing_promotable = [
        scenario for scenario in PROMOTABLE_SCENARIOS if scenario not in by_scenario
    ]
    promotable_pass = not missing_promotable and all(
        bool(by_scenario[scenario]["passes_all_gates"])
        for scenario in PROMOTABLE_SCENARIOS
    )
    return {
        "promotion_version": MAKER_PROMOTION_VERSION,
        "strategy_name": strategy_names[0],
        "maker_contract_hash": contract_hashes[0],
        "promotion_ready": bool(promotable_pass),
        "execution_authorized": False,
        "maker_rebates_included": False,
        "promotable_scenarios": list(PROMOTABLE_SCENARIOS),
        "diagnostic_scenarios": list(DIAGNOSTIC_SCENARIOS),
        "missing_promotable_scenarios": missing_promotable,
        "policy": _json_safe(asdict(policy)),
        "scenarios": scenario_rows,
    }


def _assess_scenario(
    frame: pd.DataFrame,
    scenario: str,
    policy: MakerPromotionPolicy,
) -> dict[str, Any]:
    filled = frame[
        (frame["_filled_size"] > 0)
        & frame["_settled_bool"].notna()
        & frame["_settlement_pnl"].notna()
    ].copy()
    exposure_maps = _map_count(frame)
    filled_maps = _map_count(filled)
    total_filled = float(filled["_filled_size"].sum())
    total_pnl = float(filled["_settlement_pnl"].sum())
    pnl_per_share = total_pnl / total_filled if total_filled > 0 else None
    cluster_column = _cluster_column(filled)
    bootstrap_lower = _cluster_bootstrap_lower(
        filled,
        cluster_column=cluster_column,
        repetitions=policy.bootstrap_repetitions,
        alpha=policy.bootstrap_alpha,
    )
    league_metrics = _league_metrics(filled)
    markouts = {
        str(horizon_ms): _weighted_mean(
            filled[f"liquidation_markout_{horizon_ms}ms"],
            filled["_filled_size"],
        )
        for horizon_ms in policy.required_markout_horizons_ms
    }
    gates = {
        "minimum_exposure_maps": exposure_maps >= policy.minimum_exposure_maps,
        "minimum_filled_maps": filled_maps >= policy.minimum_filled_maps,
        "positive_settlement_pnl": total_pnl > 0,
        "positive_pnl_per_share": pnl_per_share is not None and pnl_per_share > 0,
        "cluster_bootstrap_lower_above_zero": (
            bootstrap_lower is not None and bootstrap_lower > 0
        ),
        "minimum_league_representation": (
            league_metrics["league_count"] >= policy.minimum_leagues
        ),
        "league_profit_concentration": (
            league_metrics["maximum_positive_profit_share"]
            <= policy.maximum_league_profit_share
        ),
        "positive_without_best_league": (
            league_metrics["pnl_without_best_league"] > 0
        ),
        **{
            f"positive_liquidation_markout_{horizon_ms}ms": (
                markouts[str(horizon_ms)] is not None
                and markouts[str(horizon_ms)] > 0
            )
            for horizon_ms in policy.required_markout_horizons_ms
        },
    }
    promotable = scenario in PROMOTABLE_SCENARIOS
    return {
        "scenario": scenario,
        "promotable": promotable,
        "orders": int(frame["order_id"].nunique()),
        "exposure_maps": exposure_maps,
        "filled_orders": int(filled["order_id"].nunique()),
        "filled_maps": filled_maps,
        "total_filled_size": total_filled,
        "settlement_pnl_usdc": total_pnl,
        "settlement_pnl_per_share": pnl_per_share,
        "cluster_column": cluster_column,
        "cluster_count": (
            int(filled[cluster_column].nunique())
            if cluster_column is not None and not filled.empty
            else 0
        ),
        "cluster_bootstrap_lower_pnl_per_share": bootstrap_lower,
        "liquidation_markout_per_share": markouts,
        **league_metrics,
        "gates": gates,
        "passes_all_gates": bool(promotable and all(gates.values())),
    }


def _settlement_pnl(row: pd.Series) -> float | None:
    filled = float(row["_filled_size"])
    won = row["_settled_bool"]
    price = _float_or_none(row.get("price"))
    if filled <= 0 or won is None or price is None:
        return None
    side = str(row.get("side") or "").upper()
    if side == "BUY":
        return filled * ((1.0 - price) if won else -price)
    if side == "SELL":
        return filled * (price if not won else -(1.0 - price))
    return None


def _map_count(frame: pd.DataFrame) -> int:
    if frame.empty:
        return 0
    keys = ["match_id"]
    if "current_game_number" in frame.columns:
        keys.append("current_game_number")
    return int(frame[keys].drop_duplicates().shape[0])


def _cluster_column(frame: pd.DataFrame) -> str | None:
    for column in ("series_id", "tournament_day", "match_id"):
        if column in frame.columns and frame[column].notna().any():
            return column
    return None


def _cluster_bootstrap_lower(
    frame: pd.DataFrame,
    *,
    cluster_column: str | None,
    repetitions: int,
    alpha: float,
) -> float | None:
    if frame.empty or cluster_column is None:
        return None
    clusters = []
    for _, group in frame.groupby(cluster_column, sort=True, dropna=False):
        clusters.append(
            (
                float(group["_settlement_pnl"].sum()),
                float(group["_filled_size"].sum()),
            )
        )
    if len(clusters) < 2:
        return None
    seed_material = "|".join(
        f"{pnl:.12f}:{size:.12f}" for pnl, size in clusters
    )
    seed = int.from_bytes(
        hashlib.sha256(seed_material.encode("utf-8")).digest()[:8],
        "big",
    )
    rng = np.random.default_rng(seed)
    values: list[float] = []
    for _ in range(repetitions):
        indices = rng.integers(0, len(clusters), len(clusters))
        pnl = sum(clusters[index][0] for index in indices)
        size = sum(clusters[index][1] for index in indices)
        if size > 0:
            values.append(pnl / size)
    return float(np.quantile(values, alpha)) if values else None


def _league_metrics(frame: pd.DataFrame) -> dict[str, Any]:
    if frame.empty:
        return {
            "league_count": 0,
            "best_league": None,
            "maximum_positive_profit_share": 1.0,
            "pnl_without_best_league": 0.0,
        }
    league = (
        frame.assign(_league=frame["league_id"].fillna("unknown").astype(str))
        .groupby("_league", sort=True)["_settlement_pnl"]
        .sum()
        .sort_values(ascending=False)
    )
    best_league = str(league.index[0])
    positive_total = float(league.clip(lower=0).sum())
    maximum_share = (
        float(max(float(league.iloc[0]), 0.0) / positive_total)
        if positive_total > 0
        else 1.0
    )
    return {
        "league_count": int(len(league)),
        "best_league": best_league,
        "maximum_positive_profit_share": maximum_share,
        "pnl_without_best_league": float(league.iloc[1:].sum()),
    }


def _weighted_mean(values: pd.Series, weights: pd.Series) -> float | None:
    numeric_values = pd.to_numeric(values, errors="coerce")
    numeric_weights = pd.to_numeric(weights, errors="coerce")
    mask = numeric_values.notna() & numeric_weights.notna() & (numeric_weights > 0)
    if not mask.any():
        return None
    return float(np.average(numeric_values[mask], weights=numeric_weights[mask]))


def run_maker_promotion_report(*, fill_results_path: Path) -> dict[str, Any]:
    return assess_maker_candidate(_read_frame(fill_results_path))


def format_maker_promotion_report(
    result: dict[str, Any],
    output_format: str,
) -> str:
    if output_format == "json":
        return json.dumps(result, indent=2, sort_keys=True, default=str)
    lines = [
        "# Maker strategy promotion assessment",
        "",
        f"- Version: `{result['promotion_version']}`",
        f"- Strategy: `{result['strategy_name']}`",
        f"- Promotion ready: **{str(result['promotion_ready']).upper()}**",
        "- Execution authorized: **FALSE**",
        "- Maker rebates included: **FALSE**",
        "",
        "| Scenario | Maps | Filled maps | P&L/share | Bootstrap lower | Pass |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for row in result["scenarios"]:
        lines.append(
            "| {scenario} | {exposure_maps} | {filled_maps} | "
            "{settlement_pnl_per_share} | "
            "{cluster_bootstrap_lower_pnl_per_share} | {passes_all_gates} |".format(
                **row
            )
        )
    return "\n".join(lines) + "\n"


def add_maker_promotion_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--fill-results", required=True)
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown")
    parser.add_argument("--output", default=None)


def _empty_assessment(policy: MakerPromotionPolicy) -> dict[str, Any]:
    return {
        "promotion_version": MAKER_PROMOTION_VERSION,
        "strategy_name": None,
        "maker_contract_hash": None,
        "promotion_ready": False,
        "execution_authorized": False,
        "maker_rebates_included": False,
        "promotable_scenarios": list(PROMOTABLE_SCENARIOS),
        "diagnostic_scenarios": list(DIAGNOSTIC_SCENARIOS),
        "missing_promotable_scenarios": list(PROMOTABLE_SCENARIOS),
        "policy": _json_safe(asdict(policy)),
        "scenarios": [],
    }


def _read_frame(path: Path) -> pd.DataFrame:
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path)
    if path.suffix.lower() in {".parquet", ".pq"}:
        return pd.read_parquet(path)
    raise ValueError("fill results must be CSV or Parquet")


def _unique_nonempty(series: pd.Series) -> list[str]:
    return sorted(
        {
            str(value)
            for value in series.dropna().tolist()
            if str(value)
        }
    )


def _bool_or_none(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if value in (1, "1", "true", "True", "yes", "YES"):
        return True
    if value in (0, "0", "false", "False", "no", "NO"):
        return False
    return None


def _float_or_none(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if pd.notna(parsed) else None


def _json_safe(value: Any) -> Any:
    if isinstance(value, tuple):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    return value


def _require_columns(frame: pd.DataFrame, required: set[str], label: str) -> None:
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"{label} missing required columns: {missing}")
