"""Research-only routing across provably equivalent Polymarket contracts."""

from __future__ import annotations

from typing import Any

import pandas as pd


CONTRACT_ROUTER_VERSION = "equivalent_contract_router_v1"


def route_equivalent_candidates(candidates: pd.DataFrame) -> pd.DataFrame:
    """Choose the highest conservative edge within exact settlement groups."""
    required = {
        "settlement_equivalence_id",
        "settlement_rule_hash",
        "submitted_monotonic_ns",
        "conservative_edge",
        "size",
        "asset_id",
    }
    _require_columns(candidates, required, "maker candidates")
    if candidates.empty:
        return candidates.copy()
    frame = candidates.copy()
    invalid_hash = ~frame["settlement_rule_hash"].astype(str).map(_is_sha256)
    if invalid_hash.any():
        raise ValueError("every routed candidate requires a settlement_rule_hash")
    if frame["settlement_equivalence_id"].isna().any() or frame[
        "settlement_equivalence_id"
    ].astype(str).eq("").any():
        raise ValueError("every routed candidate requires settlement_equivalence_id")
    group_keys = ["settlement_equivalence_id", "submitted_monotonic_ns"]
    for _, group in frame.groupby(group_keys, sort=True, dropna=False):
        if group["settlement_rule_hash"].astype(str).nunique() != 1:
            raise ValueError(
                "settlement-equivalent candidates have conflicting rule hashes"
            )
    return (
        frame.sort_values(
            group_keys + ["conservative_edge", "size", "asset_id"],
            ascending=[True, True, False, False, True],
            kind="stable",
        )
        .drop_duplicates(group_keys, keep="first")
        .reset_index(drop=True)
    )


def observe_complement_locks(
    pairs: pd.DataFrame,
    *,
    atomicity_buffer_per_pair: float = 0.01,
) -> pd.DataFrame:
    """Flag exact YES/NO lock opportunities without creating paired orders."""
    required = {
        "condition_id",
        "settlement_rule_hash",
        "yes_token_id",
        "no_token_id",
        "yes_ask",
        "no_ask",
        "yes_taker_fee_per_share",
        "no_taker_fee_per_share",
    }
    _require_columns(pairs, required, "complement pairs")
    if atomicity_buffer_per_pair < 0:
        raise ValueError("atomicity buffer cannot be negative")
    rows: list[dict[str, Any]] = []
    for row in pairs.to_dict(orient="records"):
        rule_hash = str(row.get("settlement_rule_hash") or "")
        if not _is_sha256(rule_hash):
            continue
        numeric = {
            key: _float_or_none(row.get(key))
            for key in (
                "yes_ask",
                "no_ask",
                "yes_taker_fee_per_share",
                "no_taker_fee_per_share",
            )
        }
        if any(value is None for value in numeric.values()):
            continue
        assert all(value is not None for value in numeric.values())
        total_cost = sum(float(value) for value in numeric.values())
        locked_edge = 1.0 - total_cost - atomicity_buffer_per_pair
        rows.append(
            {
                **row,
                "router_version": CONTRACT_ROUTER_VERSION,
                "total_pair_cost": total_cost,
                "atomicity_buffer_per_pair": atomicity_buffer_per_pair,
                "locked_edge_per_pair": locked_edge,
                "observer_candidate": locked_edge > 0,
                "execution_authorized": False,
            }
        )
    return pd.DataFrame(rows)


def _is_sha256(value: str) -> bool:
    return len(value) == 64 and all(
        character in "0123456789abcdef" for character in value
    )


def _float_or_none(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if pd.notna(parsed) else None


def _require_columns(frame: pd.DataFrame, required: set[str], label: str) -> None:
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"{label} missing required columns: {missing}")
