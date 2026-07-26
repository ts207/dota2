from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from dota2bot.exposure_manager import ExposureManager
from dota2bot.family_registry import failed_strategy_names, load_family_registry
from dota2bot.paper_strategy_logger import train_and_save_paper_model_bundle
from dota2bot.runtime_supervisor import runtime_processes
from dota2bot.strategy_contract import (
    CONFIRMATORY_SPECS,
    EXECUTION_MODE_RESEARCH_ONLY,
    PAPER_RULE_SPECS,
    SYSTEM_EXECUTION_MODE,
)


def test_failed_family_registry_is_evidence_addressed_and_complete():
    registry = load_family_registry()

    assert registry["system_mode"] == EXECUTION_MODE_RESEARCH_ONLY
    assert failed_strategy_names() == frozenset(spec.strategy_name for spec in PAPER_RULE_SPECS)
    family = registry["families"]["gettoplive_kill_momentum"]
    assert family["status"] == "failed"
    assert family["live_risk_eligible"] is False
    assert family["forward_validation_eligible"] is False
    assert len(family["evidence"]) == 2


def test_research_only_mode_has_zero_confirmatory_strategies():
    assert SYSTEM_EXECUTION_MODE == EXECUTION_MODE_RESEARCH_ONLY
    assert CONFIRMATORY_SPECS == ()
    assert {spec.execution_role for spec in PAPER_RULE_SPECS} == {"disabled"}


def test_research_only_mode_blocks_injected_confirmatory_position():
    decisions = pd.DataFrame(
        [
            {
                "decision_id": "legacy-confirmatory",
                "strategy_name": "legacy",
                "candidate_group": "primary",
                "execution_role": "confirmatory",
                "signal": True,
                "match_id": "m1",
                "current_game_number": 1,
                "side": "YES",
                "ask": 0.5,
                "received_at_ns": 1,
            }
        ]
    )

    position = ExposureManager().process_decisions(decisions).iloc[0]

    assert position["blocked_reason"] == "research_only_no_real_exposure"
    assert position["counts_as_real_exposure"] == False  # noqa: E712
    assert position["shares"] == 0
    assert position["notional"] == 0


def test_runtime_is_collection_only_in_research_mode(tmp_path: Path):
    assert {process.name for process in runtime_processes(tmp_path)} == {
        "live-log",
        "settle-live",
        "microstructure-log",
        "gc-daemon",
    }


def test_freeze_cli_path_cannot_start_new_validation_epoch(tmp_path: Path):
    with pytest.raises(ValueError, match="system mode is RESEARCH_ONLY"):
        train_and_save_paper_model_bundle(
            executable_path=tmp_path / "unused.parquet",
            artifact_dir=tmp_path / "artifact",
        )
