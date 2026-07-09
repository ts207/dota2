"""Guards against a trained feature silently going constant in production.

`side_tower` was NULL in every live decision row for the whole forward-paper
window. Nothing crashed, because the model pipeline imputes missing numerics
with the training median, so the feature just stopped carrying information.
No report surfaced it. These tests make that failure mode loud.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from dota2bot.side_features import (
    add_side_features,
    add_time_delta,
    bit_count,
    decode_top_live_tower_state,
)


# A pre-horn game: every lane tower standing. Taken from the backtest dataset,
# where this building_state always pairs with tower_state == 4194303.
FRESH_GAME_BUILDING_STATE = 4784201
FRESH_GAME_TOWER_STATE = 4194303


def test_decode_reproduces_real_tower_state_for_fresh_game():
    assert decode_top_live_tower_state(FRESH_GAME_BUILDING_STATE) == FRESH_GAME_TOWER_STATE


def test_decode_treats_zero_as_absent_not_as_total_destruction():
    # proto3 scalars default to 0 when unset. A live game never reports 0 --
    # even pre-horn every lane group reads 0b001. Decoding 0 as "all lane
    # towers down" would hand the model a maximally wrong structure signal.
    assert decode_top_live_tower_state(0) is None


@pytest.mark.parametrize("value", [None, float("nan"), "junk", object()])
def test_decode_rejects_unusable_values(value):
    assert decode_top_live_tower_state(value) is None


def test_decoded_tower_state_yields_symmetric_side_counts():
    decoded = decode_top_live_tower_state(FRESH_GAME_BUILDING_STATE)
    assert bit_count(decoded, range(0, 11)) == 11
    assert bit_count(decoded, range(11, 22)) == 11


def test_side_tower_is_populated_when_building_state_is_present():
    """The parity check proper: a live-shaped frame must not produce a
    constant side_tower / structure_score."""
    frame = _live_shaped_frame()
    featured = add_side_features(frame, min_game_time_sec=0)

    assert featured["side_tower"].notna().all(), "side_tower went NULL on live-shaped input"
    assert featured["side_tower"].nunique() > 1, "side_tower is constant; the feature is dead"
    assert featured["structure_score"].nunique() > 1, "structure_score is constant"


def test_side_tower_flips_sign_with_side():
    frame = _live_shaped_frame()
    featured = add_side_features(frame, min_game_time_sec=0)
    radiant = featured[featured.side_is_radiant].iloc[0]
    dire = featured[~featured.side_is_radiant].iloc[0]
    assert radiant["side_tower"] == -dire["side_tower"]


def test_time_delta_caps_lookback_on_sparse_snapshots():
    """A 100s window must not silently become a 700s window."""
    frame = pd.DataFrame(
        {
            "match_id": ["m"] * 3,
            "received_at_ns": [1, 2, 3],
            # 0 -> 700 is a 700s gap; the middle row is a normal 120s step.
            "game_time_sec": [0.0, 700.0, 820.0],
            "total_kills": [0.0, 10.0, 12.0],
        }
    )
    out = add_time_delta(frame, "total_kills", 100, "kills_change_100s")
    by_time = out.set_index("game_time_sec")["kills_change_100s"]

    assert np.isnan(by_time.loc[0.0]), "first row has no prior snapshot"
    # Reference for t=700 is t=0, a 700s lookback. Cap is 2*100=200s.
    assert np.isnan(by_time.loc[700.0]), "700s lookback must not satisfy a 100s window"
    # Reference for t=820 is t=700, a 120s lookback: within the 200s cap.
    assert by_time.loc[820.0] == pytest.approx(2.0)


def test_time_delta_still_looks_strictly_backward():
    frame = pd.DataFrame(
        {
            "match_id": ["m"] * 3,
            "received_at_ns": [1, 2, 3],
            "game_time_sec": [0.0, 100.0, 200.0],
            "total_kills": [0.0, 5.0, 9.0],
        }
    )
    out = add_time_delta(frame, "total_kills", 100, "d")
    by_time = out.set_index("game_time_sec")["d"]
    assert by_time.loc[100.0] == pytest.approx(5.0)  # 5 - 0, not 9 - 5
    assert by_time.loc[200.0] == pytest.approx(4.0)  # 9 - 5, never peeks ahead


def _live_shaped_frame() -> pd.DataFrame:
    """Two sides of one snapshot, shaped like a live side snapshot.

    tower_state is absent, exactly as the raw live feed delivers it. The shared
    feature builder must recover it from building_state.
    """
    # Radiant has lost its top T1; dire is untouched.
    building_state = (0b011 | (0b001 << 3) | (0b001 << 6)) | (
        (0b001 | (0b001 << 3) | (0b001 << 6)) << 16
    )
    rows = []
    for side_is_radiant in (True, False):
        rows.append(
            {
                "match_id": "m1",
                "side": "radiant" if side_is_radiant else "dire",
                "label_market_bucket": "MAP_WINNER",
                "received_at_ns": 1,
                "game_time_sec": 1200.0,
                "side_is_radiant": side_is_radiant,
                "radiant_lead": 3000.0,
                "net_worth_diff": 3000.0,
                "radiant_score": 12,
                "dire_score": 7,
                "building_state": building_state,
                "tower_state": None,
                "book_best_ask": 0.45,
                "book_best_bid": 0.43,
                "book_ask_size": 500.0,
                "book_age_ms": 200.0,
            }
        )
    return pd.DataFrame(rows)
