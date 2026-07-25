import hashlib
from typing import Any

import pandas as pd
import pytest

from dota2bot.exposure_manager import ExposureManager, DEFAULT_LIMITS
from dota2bot.strategy_contract import EXECUTION_MODE_FORWARD_VALIDATION, PAPER_DECISION_SPECS


def _manager(limits=None) -> ExposureManager:
    return ExposureManager(
        limits=limits,
        execution_mode=EXECUTION_MODE_FORWARD_VALIDATION,
    )


def _row(
    strategy_name="paper_winprob_logistic_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg",
    match_id="test_match",
    current_game_number=1,
    side="team_a",
    entry_ns=1000 * 1000 * 1000,
    decision_id="d1",
    pnl_slip_2c=1.5,
    ask=0.5,
) -> dict[str, Any]:
    return {
        "signal": True,
        "decision_id": decision_id,
        "strategy_name": strategy_name,
        "match_id": match_id,
        "current_game_number": current_game_number,
        "side": side,
        "received_at_ns": entry_ns,
        "pnl_slip_2c": pnl_slip_2c,
        "ask": ask,
    }


def test_current_strategies_get_limits():
    manager = _manager()
    for spec in PAPER_DECISION_SPECS:
        strat = spec.strategy_name
        assert strat in manager.limits
        limit = manager.limits[strat]
        assert limit.strategy_name == strat
        if getattr(spec, "execution_role", "") in {"control", "disabled"}:
            assert limit.max_entries_per_map == 0
        else:
            assert limit.max_entries_per_map == 1


def test_opposite_side_blocked():
    manager = _manager()
    decisions = pd.DataFrame([
        _row(side="team_a", decision_id="d1"),
        _row(side="team_b", decision_id="d2", entry_ns=1000 * 1000 * 1000 + 1),
    ])
    pos = manager.process_decisions(decisions)
    assert len(pos) == 2
    assert pd.isna(pos.iloc[0]["blocked_reason"])
    assert pos.iloc[1]["blocked_reason"] == "opposite_side_already_held_strategy"


def test_same_side_repeated_blocked_at_cap_1():
    manager = _manager()
    decisions = pd.DataFrame([
        _row(side="team_a", decision_id="d1"),
        _row(side="team_a", decision_id="d2", entry_ns=1000 * 1000 * 1000 + 400 * 1e9), # after cooldown
    ])
    pos = manager.process_decisions(decisions)
    assert len(pos) == 2
    assert pd.isna(pos.iloc[0]["blocked_reason"])
    assert "max_entries_reached" in pos.iloc[1]["blocked_reason"]


def test_cooldown_blocks_second_entry():
    from dataclasses import replace
    # Need to change cap to 2 to see cooldown block
    mod_limits = {k: replace(v, max_entries_per_map=2) for k, v in DEFAULT_LIMITS.items()}
    manager = _manager(mod_limits)
    
    decisions = pd.DataFrame([
        _row(side="team_a", decision_id="d1"),
        _row(side="team_a", decision_id="d2", entry_ns=1000 * 1000 * 1000 + 200 * 1e9), # < 300s
    ])
    pos = manager.process_decisions(decisions)
    assert len(pos) == 2
    assert pd.isna(pos.iloc[0]["blocked_reason"])
    assert "cooldown_active" in pos.iloc[1]["blocked_reason"]


def test_cap_2_allows_two_blocks_third():
    from dataclasses import replace
    mod_limits = {k: replace(v, max_entries_per_map=2) for k, v in DEFAULT_LIMITS.items()}
    manager = _manager(mod_limits)
    
    decisions = pd.DataFrame([
        _row(side="team_a", decision_id="d1", entry_ns=1000 * 1e9),
        _row(side="team_a", decision_id="d2", entry_ns=2000 * 1e9), # 1000s later
        _row(side="team_a", decision_id="d3", entry_ns=3000 * 1e9), # another 1000s later
    ])
    pos = manager.process_decisions(decisions)
    assert len(pos) == 3
    assert pd.isna(pos.iloc[0]["blocked_reason"])
    assert pd.isna(pos.iloc[1]["blocked_reason"])
    assert "max_entries_reached" in pos.iloc[2]["blocked_reason"]


def test_deterministic_position_id():
    manager1 = _manager()
    manager2 = _manager()
    decisions = pd.DataFrame([_row()])
    
    pos1 = manager1.process_decisions(decisions)
    pos2 = manager2.process_decisions(decisions)
    
    assert pos1.iloc[0]["position_id"] == pos2.iloc[0]["position_id"]
    
    expected_id = hashlib.sha1(b"d1|paper_winprob_logistic_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg|test_match::1|v2").hexdigest()
    assert pos1.iloc[0]["position_id"] == expected_id


def test_shares_aware_pnl():
    from dataclasses import replace
    mod_limits = {k: replace(v, max_shares_per_entry=2.5) for k, v in DEFAULT_LIMITS.items()}
    manager = _manager(mod_limits)
    
    decisions = pd.DataFrame([_row(pnl_slip_2c=2.0)])
    pos = manager.process_decisions(decisions)
    
    assert pos.iloc[0]["shares"] == 2.5
    assert pos.iloc[0]["pnl_per_share_2c"] == 2.0
    assert pos.iloc[0]["position_pnl_2c"] == 5.0


def test_load_state_append():
    manager = _manager()
    decisions1 = pd.DataFrame([_row(side="team_a", decision_id="d1")])
    pos1 = manager.process_decisions(decisions1)
    
    # Simulate append by creating a new manager and loading state
    manager2 = _manager()
    manager2.load_state(pos1)
    
    # Try to insert same map again
    decisions2 = pd.DataFrame([_row(side="team_a", decision_id="d2", entry_ns=1000 * 1000 * 1000 + 400 * 1e9)])
    pos2 = manager2.process_decisions(decisions2)
    
    assert "max_entries_reached" in pos2.iloc[0]["blocked_reason"]


def test_portfolio_opposite_side_blocking():
    from dota2bot.exposure_manager import ExposureManager, ExposureLimit
    limits = {
        "primary": ExposureLimit("primary", max_entries_per_map=1, block_opposite_side_portfolio=True),
        "gettoplive_candidate": ExposureLimit("gettoplive_candidate", max_entries_per_map=1, block_opposite_side_portfolio=True)
    }
    mgr = _manager(limits)
    
    # Primary buys radiant
    decisions = pd.DataFrame([{
        "decision_id": "d1",
        "strategy_name": "primary",
        "candidate_group": "primary",
        "match_id": "m1",
        "current_game_number": 1,
        "side": "radiant",
        "signal": True
    }])
    pos1 = mgr.process_decisions(decisions)
    assert pos1.iloc[0]["blocked_reason"] is None
    
    # GetTopLive buys dire on same map -> blocked
    decisions2 = pd.DataFrame([{
        "decision_id": "d2",
        "strategy_name": "gettoplive_candidate",
        "candidate_group": "gettoplive_candidate",
        "match_id": "m1",
        "current_game_number": 1,
        "side": "dire",
        "signal": True
    }])
    pos2 = mgr.process_decisions(decisions2)
    assert pos2.iloc[0]["blocked_reason"] == "opposite_side_already_held_portfolio"


def test_benchmark_contamination_portfolio_blocking():
    from dota2bot.exposure_manager import ExposureManager, ExposureLimit
    limits = {
        "primary": ExposureLimit("primary", max_entries_per_map=1, block_opposite_side_portfolio=True),
        "gettoplive_candidate": ExposureLimit("gettoplive_candidate", max_entries_per_map=1, block_opposite_side_portfolio=True),
        "benchmark": ExposureLimit("benchmark", max_entries_per_map=1, block_opposite_side_portfolio=False)
    }
    mgr = _manager(limits)
    
    decisions = pd.DataFrame([
        {
            "decision_id": "d1",
            "candidate_group": "benchmark",
            "strategy_name": "benchmark",
            "match_id": "m1",
            "current_game_number": 1,
            "side": "radiant",
            "signal": True
        },
        {
            "decision_id": "d2",
            "candidate_group": "primary",
            "strategy_name": "primary",
            "match_id": "m1",
            "current_game_number": 1,
            "side": "dire",
            "signal": True
        },
        {
            "decision_id": "d3",
            "candidate_group": "gettoplive_candidate",
            "strategy_name": "gettoplive_candidate",
            "match_id": "m1",
            "current_game_number": 1,
            "side": "radiant",
            "signal": True
        }
    ])
    pos = mgr.process_decisions(decisions)
    # primary shouldn't be blocked by benchmark
    assert pd.isna(pos.iloc[1]["blocked_reason"])
    # gettoplive_candidate should be blocked by primary
    assert pos.iloc[2]["blocked_reason"] == "opposite_side_already_held_portfolio"


def test_shadow_strategies_use_independent_virtual_ledgers():
    manager = _manager()
    first_strategy = "paper_winprob_logistic_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg"
    second_strategy = "paper_market_momentum_logistic_mapequiv_ask20_50_e05_gt600_shadow_v1"
    decisions = pd.DataFrame(
        [
            {
                **_row(
                    strategy_name=first_strategy,
                    side="radiant",
                    decision_id="shadow-1",
                ),
                "execution_role": "shadow",
            },
            {
                **_row(
                    strategy_name=second_strategy,
                    side="dire",
                    decision_id="shadow-2",
                    entry_ns=1000 * 1000 * 1000 + 1,
                ),
                "execution_role": "shadow",
            },
        ]
    )

    positions = manager.process_decisions(decisions)

    assert positions["blocked_reason"].isna().all()
    assert set(positions["risk_ledger"]) == {
        f"virtual:{first_strategy}",
        f"virtual:{second_strategy}",
    }
    assert not positions["counts_as_real_exposure"].any()
    assert manager.real_positions_by_map == {}


def test_shadow_position_cannot_block_confirmatory_real_risk():
    manager = _manager()
    decisions = pd.DataFrame(
        [
            {
                **_row(
                    strategy_name="paper_winprob_logistic_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg",
                    side="radiant",
                    decision_id="shadow",
                ),
                "execution_role": "shadow",
            },
            {
                **_row(
                    strategy_name="paper_market_momentum_logistic_mapequiv_ask20_50_e05_gt600_shadow_v1",
                    side="dire",
                    decision_id="confirmatory",
                    entry_ns=1000 * 1000 * 1000 + 1,
                ),
                "execution_role": "confirmatory",
            },
        ]
    )

    positions = manager.process_decisions(decisions)

    assert positions["blocked_reason"].isna().all()
    assert positions.iloc[1]["risk_ledger"] == "real"
    assert bool(positions.iloc[1]["counts_as_real_exposure"]) is True
