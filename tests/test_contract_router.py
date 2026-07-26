from __future__ import annotations

import pandas as pd
import pytest

from dota2bot.contract_router import (
    observe_complement_locks,
    route_equivalent_candidates,
)


def test_router_selects_best_edge_only_with_matching_settlement_proof():
    candidates = pd.DataFrame(
        [
            {
                "settlement_equivalence_id": "same-outcome",
                "settlement_rule_hash": "a" * 64,
                "submitted_monotonic_ns": 100,
                "conservative_edge": 0.04,
                "size": 5,
                "asset_id": "worse",
            },
            {
                "settlement_equivalence_id": "same-outcome",
                "settlement_rule_hash": "a" * 64,
                "submitted_monotonic_ns": 100,
                "conservative_edge": 0.06,
                "size": 5,
                "asset_id": "better",
            },
        ]
    )

    routed = route_equivalent_candidates(candidates)

    assert routed["asset_id"].tolist() == ["better"]

    candidates.loc[1, "settlement_rule_hash"] = "b" * 64
    with pytest.raises(ValueError, match="conflicting rule hashes"):
        route_equivalent_candidates(candidates)


def test_complement_lock_is_observer_only_and_includes_atomicity_buffer():
    pairs = pd.DataFrame(
        [
            {
                "condition_id": "condition",
                "settlement_rule_hash": "a" * 64,
                "yes_token_id": "yes",
                "no_token_id": "no",
                "yes_ask": 0.48,
                "no_ask": 0.48,
                "yes_taker_fee_per_share": 0.005,
                "no_taker_fee_per_share": 0.005,
            }
        ]
    )

    observed = observe_complement_locks(
        pairs,
        atomicity_buffer_per_pair=0.01,
    ).iloc[0]

    assert bool(observed["observer_candidate"]) is True
    assert bool(observed["execution_authorized"]) is False
    assert observed["locked_edge_per_pair"] > 0
