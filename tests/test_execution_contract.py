from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dota2bot.execution_contract import (
    attach_execution_contract,
    validate_execution_contract,
)
from dota2bot.exposure_manager import ExposureManager
from dota2bot.paper_exit_logger import build_exit_decisions
from dota2bot.paper_strategy_logger import (
    PAPER_MODEL_SPECS,
    PaperModelBundle,
    save_paper_model_bundle,
    run_paper_log,
    score_paper_decisions,
    validate_paper_model_artifact,
)
from dota2bot.schemas import SIDE_SNAPSHOT_COLUMNS
from dota2bot.strategy_contract import CONFIRMATORY_SPECS, PAPER_DECISION_SPECS


class FixedProbModel:
    def predict_proba(self, frame: pd.DataFrame):
        return np.tile([0.25, 0.75], (len(frame), 1))


def _bundle() -> PaperModelBundle:
    return PaperModelBundle(
        models={
            spec.model_name: (FixedProbModel(), ["book_best_ask"])
            for spec in PAPER_MODEL_SPECS
        },
        specs=list(PAPER_MODEL_SPECS),
        training_cutoff="2026-07-25T00:00:00+00:00",
    )


def _artifact(tmp_path: Path) -> Path:
    artifact = tmp_path / "artifact"
    save_paper_model_bundle(_bundle(), artifact_dir=artifact, frozen_at_ns=100)
    return artifact


def _side_row() -> dict:
    row = {column: None for column in SIDE_SNAPSHOT_COLUMNS}
    row.update(
        {
            "match_id": "m1",
            "market_id": "market-1",
            "market_scope": "map_winner_explicit",
            "label_market_bucket": "MAP_WINNER",
            "current_game_number": 1,
            "token_id": "token-1",
            "side": "YES",
            "side_is_radiant": True,
            "received_at_utc": "2026-07-25T00:00:00+00:00",
            "received_at_ns": 200,
            "book_received_at_ns": 200,
            "book_age_ms": 100,
            "book_best_bid": 0.49,
            "book_best_ask": 0.50,
            "book_ask_size": 100,
            "book_spread": 0.01,
            "executable_snapshot": True,
            "quality_reason": "ok",
            "game_time_sec": 900,
            "radiant_lead": 5000,
            "net_worth_diff": 5000,
            "radiant_score": 20,
            "dire_score": 15,
            "source_update_age_sec": 0,
        }
    )
    return row


def test_fresh_freeze_has_valid_complete_contract(tmp_path: Path):
    artifact = _artifact(tmp_path)

    result = validate_paper_model_artifact(artifact_dir=artifact)

    assert result["valid"] is True
    assert result["contract"]["valid"] is True
    assert len(result["contract"]["contract_hash"]) == 64
    assert result["contract"]["validation_epoch_id"]


def test_feature_implementation_mutation_changes_contract(tmp_path: Path):
    artifact = _artifact(tmp_path)
    fake_root = tmp_path / "repo"
    shutil.copytree(Path("validation"), fake_root / "validation")
    shutil.copytree(Path("dota2bot"), fake_root / "dota2bot")
    feature_file = fake_root / "dota2bot" / "side_features.py"
    feature_file.write_text("FEATURE_VERSION = 1\n", encoding="utf-8")
    attach_execution_contract(artifact_dir=artifact, repository_root=fake_root)
    validate_execution_contract(artifact_dir=artifact, repository_root=fake_root)

    feature_file.write_text("FEATURE_VERSION = 2\n", encoding="utf-8")

    with pytest.raises(ValueError, match="execution contract mismatch"):
        validate_execution_contract(artifact_dir=artifact, repository_root=fake_root)


def test_exit_parameter_mutation_changes_contract(tmp_path: Path):
    artifact = _artifact(tmp_path)

    with pytest.raises(ValueError, match="execution contract mismatch"):
        validate_execution_contract(
            artifact_dir=artifact,
            exit_config={"min_exit_bid": 0.71},
        )


def test_production_scoring_validates_contract_even_when_input_is_idle(tmp_path: Path):
    artifact = _artifact(tmp_path)
    manifest_path = artifact / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["contract_hash"] = "0" * 64
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="execution contract mismatch"):
        run_paper_log(
            logs_root=tmp_path,
            artifact_dir=artifact,
            enforce_contract=True,
        )


def test_research_only_contract_has_no_confirmatory_strategy():
    assert len(CONFIRMATORY_SPECS) == 0
    assert set(spec.execution_role for spec in PAPER_DECISION_SPECS) <= {
        "confirmatory",
        "shadow",
        "control",
        "disabled",
    }


def test_contract_provenance_flows_decision_position_and_exit():
    identity = {
        "validation_epoch_id": "epoch-1",
        "contract_hash": "a" * 64,
    }
    decisions = score_paper_decisions(
        pd.DataFrame([_side_row()]),
        _bundle(),
        contract_identity=identity,
    )
    confirmatory = decisions[
        decisions["strategy_name"] == "paper_gettoplive_kill_mom_favorite_hold_v2"
    ].copy()
    confirmatory["execution_role"] = "shadow"
    confirmatory["signal"] = True
    positions = ExposureManager().process_decisions(confirmatory)
    exits = build_exit_decisions(
        entries=positions.rename(
            columns={
                "entry_received_at_ns": "received_at_ns",
                "entry_received_at_utc": "received_at_utc",
                "entry_ask": "ask",
            }
        ),
        sides=pd.DataFrame(columns=SIDE_SNAPSHOT_COLUMNS),
    )

    decision = confirmatory.iloc[0]
    position = positions.iloc[0]
    exit_row = exits.iloc[0]
    assert decision["execution_role"] == "shadow"
    assert decision["validation_epoch_id"] == "epoch-1"
    assert decision["contract_hash"] == "a" * 64
    assert len(decision["input_snapshot_id"]) == 64
    assert len(decision["input_feature_hash"]) == 64
    assert position["contract_hash"] == decision["contract_hash"]
    assert position["validation_epoch_id"] == decision["validation_epoch_id"]
    assert exit_row["contract_hash"] == decision["contract_hash"]
    assert exit_row["validation_epoch_id"] == decision["validation_epoch_id"]
