"""Shared side-relative features for research and paper decisions."""

from __future__ import annotations

from typing import Iterable

import numpy as np
import pandas as pd


RESEARCH_MIN_GAME_TIME_SEC = 600

TOWER_STATE_SCHEMA = "decoded_top_live_lane_towers_v1"
_SIDE_TOWER_ALIVE_MASK = 0x7FF


def decode_top_live_tower_state(building_state: object) -> int | None:
    """Convert a GetTopLiveGame/GC ``building_state`` into a tower alive mask.

    Neither GetTopLiveGame nor the GC's CSourceTVGameSmall expose the standard
    per-side ``tower_state`` bitmask. They expose per-lane progress bits:

        side A: 0..2 top, 3..5 mid, 6..8 bot
        side B: 16..18 top, 19..21 mid, 22..24 bot

    The highest set bit in each 3-bit lane group is the deepest exposed tier:
    0 => T1 alive, 1 => T1 down/T2 alive, 2 => T1+T2 down/T3 alive.

    Bits beyond the lane towers are not treated as T4s. Those bits turn on
    around base/rax states and produce false early T3/T4 signals when read as
    the standard mask, so T4 bits are held alive until separately validated.
    """
    if building_state is None or pd.isna(building_state):
        return None
    try:
        raw = int(building_state)
    except (TypeError, ValueError, OverflowError):
        return None

    # proto3 scalars default to 0 when unset, and a live game never reports 0:
    # even pre-horn the field is populated (every lane group reads 0b001, so
    # the smallest observed value is 4784201). A literal 0 therefore means
    # "absent", not "every lane tower has fallen".
    if raw == 0:
        return None

    low_side = _decode_top_live_side_towers(raw & 0x1FF)
    high_side = _decode_top_live_side_towers((raw >> 16) & 0x1FF)
    return low_side | (high_side << 11)


def _decode_top_live_side_towers(progress_bits: int) -> int:
    alive = (1 << 9) | (1 << 10)  # T4 state is not decodable from this source.
    for lane_base in (0, 3, 6):
        group = (progress_bits >> lane_base) & 0b111
        if group == 0:
            destroyed_count = 3
        else:
            destroyed_count = max(i for i in range(3) if group & (1 << i))
        for tier in range(destroyed_count, 3):
            alive |= 1 << (lane_base + tier)
    return alive & _SIDE_TOWER_ALIVE_MASK


def bit_count(value: object, bits: Iterable[int]) -> float:
    if pd.isna(value):
        return np.nan
    mask = int(value)
    return float(sum(1 for bit in bits if mask & (1 << bit)))


def side_from_signed(series: pd.Series, threshold: float) -> pd.Series:
    return pd.Series(
        np.select([series >= threshold, series <= -threshold], ["radiant", "dire"], default=""),
        index=series.index,
    )


LOOKBACK_SLACK_FACTOR = 2.0


def add_time_delta(
    frame: pd.DataFrame,
    value_col: str,
    seconds: int,
    out_col: str,
    *,
    max_lookback_sec: float | None = None,
) -> pd.DataFrame:
    """Backward-looking change in ``value_col`` over roughly ``seconds``.

    The reference snapshot is the newest one at or before ``t - seconds``.
    GetTopLive/GC snapshots are sparse, so that reference can sit far further
    back than requested: on live data the median actual lookback for a nominal
    100s window is 120s, with a tail out to 781s. Left uncapped, a
    "kills in the last 100s" trigger can silently mean "kills in the last 13
    minutes".

    Rows whose reference snapshot is older than ``max_lookback_sec`` yield NaN
    rather than a quietly widened window. Default cap is twice the requested
    window, which drops ~7% of otherwise-populated rows at 100s.
    """
    if max_lookback_sec is None:
        max_lookback_sec = seconds * LOOKBACK_SLACK_FACTOR

    out = frame.copy()
    out[out_col] = np.nan
    key_cols = ["match_id", "received_at_ns", "game_time_sec"]
    missing = [col for col in key_cols + [value_col] if col not in out.columns]
    if missing:
        return out
    snap = out.drop_duplicates(key_cols).sort_values(
        ["match_id", "received_at_ns", "game_time_sec"],
        kind="mergesort",
    )[key_cols + [value_col]].copy()
    snap[out_col] = np.nan
    for _, idx in snap.groupby("match_id").groups.items():
        sub = snap.loc[idx].sort_values(["received_at_ns", "game_time_sec"], kind="mergesort")
        times = sub["game_time_sec"].to_numpy(dtype=float)
        observed = pd.to_numeric(sub["received_at_ns"], errors="coerce").to_numpy(dtype=float)
        values = sub[value_col].to_numpy(dtype=float)
        deltas = np.full(len(sub), np.nan)
        for current in range(len(sub)):
            causal = (
                (observed <= observed[current])
                & (times <= times[current] - seconds)
            )
            candidate_positions = np.flatnonzero(causal)
            if not len(candidate_positions):
                continue
            candidate_times = times[candidate_positions]
            reference = candidate_positions[np.nanargmax(candidate_times)]
            actual_lookback = times[current] - times[reference]
            if actual_lookback <= max_lookback_sec:
                deltas[current] = values[current] - values[reference]
        snap.loc[sub.index, out_col] = deltas
    merged = out.merge(snap[key_cols + [out_col]], on=key_cols, how="left", suffixes=("", "_new"))
    out[out_col] = merged[f"{out_col}_new"].to_numpy()
    return out


def add_base_state_features(rows: pd.DataFrame) -> pd.DataFrame:
    frame = rows.copy()
    if "net_worth_diff" not in frame.columns:
        frame["net_worth_diff"] = np.nan
    if "radiant_lead" not in frame.columns:
        frame["radiant_lead"] = np.nan
    if "radiant_score" not in frame.columns:
        frame["radiant_score"] = np.nan
    if "dire_score" not in frame.columns:
        frame["dire_score"] = np.nan
    if "tower_state" not in frame.columns:
        frame["tower_state"] = np.nan
    if "building_state" not in frame.columns:
        frame["building_state"] = np.nan
    else:
        missing_tower = frame["tower_state"].isna() & frame["building_state"].notna()
        if missing_tower.any():
            frame.loc[missing_tower, "tower_state"] = frame.loc[missing_tower, "building_state"].apply(
                decode_top_live_tower_state
            )

    # Coerce to float to avoid object dtype issues with np.select
    rad_lead = pd.to_numeric(frame.get("radiant_lead"), errors="coerce")
    nw_diff = pd.to_numeric(frame.get("net_worth_diff"), errors="coerce")
    frame["nw_lead_clean"] = rad_lead.fillna(nw_diff).fillna(0)
    frame["abs_nw_lead"] = frame["nw_lead_clean"].abs()
    frame["score_diff"] = frame["radiant_score"] - frame["dire_score"]
    frame["abs_score_diff"] = frame["score_diff"].abs()
    frame["total_kills"] = frame["radiant_score"] + frame["dire_score"]
    frame["nw_leader"] = side_from_signed(frame["nw_lead_clean"], 0.000001).replace("", "tied")
    frame["is_radiant_nw_leader"] = frame["nw_leader"] == "radiant"
    frame["kill_leader"] = side_from_signed(frame["score_diff"], 0.000001).replace("", "tied")
    frame["leaders_agree"] = frame["nw_leader"] == frame["kill_leader"]

    frame["towers_alive_radiant"] = frame["tower_state"].apply(lambda value: bit_count(value, range(0, 11)))
    frame["towers_alive_dire"] = frame["tower_state"].apply(lambda value: bit_count(value, range(11, 22)))
    frame["tower_advantage"] = frame["towers_alive_radiant"] - frame["towers_alive_dire"]

    build_int = frame["building_state"].fillna(0).astype("int64").to_numpy()
    for side, offsets in {"radiant": [0, 3, 6], "dire": [16, 19, 22]}.items():
        lane_cols = []
        for lane_num, offset in enumerate(offsets):
            col = f"{side}_building_lane_{lane_num}_state"
            frame[col] = np.where(
                frame["building_state"].notna(),
                ((build_int >> offset) & 0b111).astype("float64"),
                np.nan,
            )
            lane_cols.append(col)
        frame[f"{side}_rax_lanes_down"] = (frame[lane_cols] >= 4).sum(axis=1).astype("float64")
        frame.loc[frame["building_state"].isna(), f"{side}_rax_lanes_down"] = np.nan

    frame["rax_lane_advantage"] = frame["dire_rax_lanes_down"] - frame["radiant_rax_lanes_down"]
    frame = frame.sort_values(["match_id", "label_market_bucket", "received_at_ns", "side"]).reset_index(drop=True)
    frame = add_time_delta(frame, "nw_lead_clean", 100, "nw_change_100s")
    frame = add_time_delta(frame, "nw_lead_clean", 120, "nw_change_120s")
    frame = add_time_delta(frame, "nw_lead_clean", 300, "nw_change_300s")
    frame = add_time_delta(frame, "total_kills", 100, "kills_change_100s")
    if "book_best_ask" in frame.columns:
        frame = add_time_delta(frame, "book_best_ask", 120, "ask_change_120s")
        frame = add_time_delta(frame, "book_best_ask", 300, "ask_change_300s")
    return frame


def add_side_features(rows: pd.DataFrame, *, min_game_time_sec: int = RESEARCH_MIN_GAME_TIME_SEC) -> pd.DataFrame:
    frame = add_base_state_features(rows)
    side_is_radiant = frame["side_is_radiant"].map(_bool_or_none)
    sign = np.where(side_is_radiant == True, 1.0, np.where(side_is_radiant == False, -1.0, np.nan))  # noqa: E712
    frame["book_age_s"] = frame["book_age_ms"] / 1000.0 if "book_age_ms" in frame.columns else np.nan
    frame["side_nw"] = sign * frame["nw_lead_clean"]
    frame["side_score"] = sign * frame["score_diff"]
    frame["side_tower"] = sign * frame["tower_advantage"]
    frame["side_rax"] = sign * frame["rax_lane_advantage"]
    frame["side_mom_100"] = sign * frame["nw_change_100s"]
    frame["side_mom_120"] = sign * frame["nw_change_120s"]
    frame["side_mom_300"] = sign * frame["nw_change_300s"]
    if "ask_change_120s" in frame.columns:
        frame["ask_delta_120"] = frame["ask_change_120s"]
    if "ask_change_300s" in frame.columns:
        frame["ask_delta_300"] = frame["ask_change_300s"]
    frame["side_kill_mom"] = sign * frame["kills_change_100s"]
    if "seconds_since_state_change" not in frame.columns:
        frame["seconds_since_state_change"] = np.nan
    if frame["seconds_since_state_change"].isna().all():
        frame["seconds_since_state_change"] = 0.0

    frame["structure_score"] = frame["side_tower"].fillna(0) + 2 * frame["side_rax"].fillna(0)
    frame["state_score"] = (
        0.00012 * frame["side_nw"].clip(-30000, 30000)
        + 0.08 * frame["side_score"].clip(-25, 25)
        + 0.00006 * frame["side_mom_100"].fillna(0).clip(-15000, 15000)
        + 0.18 * frame["side_tower"].fillna(0).clip(-8, 8)
        + 0.45 * frame["side_rax"].fillna(0).clip(-3, 3)
    )
    frame["state_prob_proxy"] = 1 / (1 + np.exp(-frame["state_score"]))
    frame["state_edge_proxy"] = frame["state_prob_proxy"] - frame["book_best_ask"]
    frame["nw_price_gap"] = frame["side_nw"] / 1000.0 - 10 * (frame["book_best_ask"] - 0.5)
    frame["scoreboard_lag"] = (frame["side_nw"] >= 3000) & (frame["side_score"] <= 3)
    frame["momentum_lag"] = (frame["side_mom_100"] >= 3000) & (frame["side_nw"] <= 10000)
    frame["structure_confirms"] = (frame["side_tower"].fillna(0) >= 1) | (frame["side_rax"].fillna(0) >= 1)
    frame["fresh"] = frame["book_age_s"] <= 60
    frame["sane_ask"] = frame["book_best_ask"].between(0.05, 0.95)
    frame["liquid"] = frame["book_ask_size"] >= 25
    frame["tradable_research"] = (
        frame["sane_ask"]
        & frame["book_best_bid"].notna()
        & (frame["book_age_ms"] <= 60_000)
        & frame["liquid"]
        & (frame["game_time_sec"] >= min_game_time_sec)
    )
    return frame


def _bool_or_none(value: object) -> bool | None:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"true", "1", "yes"}:
        return True
    if text in {"false", "0", "no"}:
        return False
    return None
