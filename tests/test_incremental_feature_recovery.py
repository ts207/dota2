from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pandas.testing as pdt
import pytest

from dota2bot.paper_strategy_logger import (
    PAPER_MODEL_SPECS,
    PaperModelBundle,
    run_paper_log,
    save_paper_model_bundle,
    validate_paper_model_artifact,
)
from dota2bot.schemas import SIDE_SNAPSHOT_COLUMNS


class FixedProbModel:
    def __init__(self, probability: float = 0.75):
        self.probability = probability

    def predict_proba(self, frame: pd.DataFrame):
        return np.tile([1.0 - self.probability, self.probability], (len(frame), 1))


def _bundle() -> PaperModelBundle:
    return PaperModelBundle(
        models={
            spec.model_name: (FixedProbModel(), ["book_best_ask"])
            for spec in PAPER_MODEL_SPECS
        },
        specs=list(PAPER_MODEL_SPECS),
        training_cutoff="2026-07-21T00:00:00+00:00",
    )


def _row(
    *,
    received_at_ns: int,
    game_time_sec: int,
    radiant_score: int,
    dire_score: int = 10,
) -> dict:
    row = {column: None for column in SIDE_SNAPSHOT_COLUMNS}
    row.update(
        {
            "match_id": "m1",
            "market_id": "market-1",
            "market_scope": "map_winner_explicit",
            "label_market_bucket": "MAP_WINNER",
            "current_game_number": 1,
            "token_id": "token-yes",
            "side": "YES",
            "side_is_radiant": True,
            "received_at_utc": "2026-07-21T00:00:00+00:00",
            "received_at_ns": received_at_ns,
            "book_received_at_ns": received_at_ns,
            "book_age_ms": 100.0,
            "book_best_bid": 0.59,
            "book_best_ask": 0.60,
            "book_ask_size": 100.0,
            "book_spread": 0.01,
            "executable_snapshot": True,
            "quality_reason": "ok",
            "game_time_sec": game_time_sec,
            "radiant_lead": 5000,
            "net_worth_diff": 5000,
            "radiant_score": radiant_score,
            "dire_score": dire_score,
            "source_update_age_sec": 0.0,
        }
    )
    return row


def _write_part(root: Path, name: str, rows: list[dict]) -> None:
    directory = root / "live_side_snapshots"
    directory.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_parquet(directory / name, index=False)


def _read_decisions(root: Path) -> pd.DataFrame:
    files = sorted((root / "strategy_decisions").glob("*.parquet"))
    return pd.concat([pd.read_parquet(path) for path in files], ignore_index=True)


def test_full_and_incremental_runs_emit_identical_boundary_decisions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        "dota2bot.paper_strategy_logger.load_paper_model_bundle",
        lambda **_: _bundle(),
    )
    artifact = tmp_path / "artifact"
    save_paper_model_bundle(_bundle(), artifact_dir=artifact, frozen_at_ns=0)
    history = _row(received_at_ns=800_000_000_000, game_time_sec=800, radiant_score=10)
    candidate = _row(received_at_ns=900_000_000_000, game_time_sec=900, radiant_score=12)

    full = tmp_path / "full"
    _write_part(full, "part-all.parquet", [history, candidate])
    run_paper_log(logs_root=full, artifact_dir=artifact, min_received_at_ns=0)

    incremental = tmp_path / "incremental"
    _write_part(incremental, "part-1.parquet", [history])
    first = run_paper_log(logs_root=incremental, artifact_dir=artifact, min_received_at_ns=0)
    _write_part(incremental, "part-2.parquet", [candidate])
    second = run_paper_log(
        logs_root=incremental,
        artifact_dir=artifact,
        min_received_at_ns=int(first["max_received_at_ns"]) + 1,
    )

    expected = _read_decisions(full)
    expected = expected[expected["received_at_ns"] == candidate["received_at_ns"]]
    actual = _read_decisions(incremental)
    actual = actual[actual["received_at_ns"] == candidate["received_at_ns"]]
    columns = [
        "decision_id",
        "strategy_name",
        "received_at_ns",
        "signal",
        "reason",
        "edge",
    ]
    pdt.assert_frame_equal(
        expected[columns].sort_values("strategy_name").reset_index(drop=True),
        actual[columns].sort_values("strategy_name").reset_index(drop=True),
        check_dtype=False,
    )
    assert second["input_rows"] == 1
    assert second["feature_context_rows"] == 1


def test_prefreeze_rows_are_context_but_never_emitted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        "dota2bot.paper_strategy_logger.load_paper_model_bundle",
        lambda **_: _bundle(),
    )
    artifact = tmp_path / "artifact"
    freeze = 850_000_000_000
    save_paper_model_bundle(_bundle(), artifact_dir=artifact, frozen_at_ns=freeze)
    _write_part(
        tmp_path,
        "part.parquet",
        [
            _row(received_at_ns=800_000_000_000, game_time_sec=800, radiant_score=10),
            _row(received_at_ns=900_000_000_000, game_time_sec=900, radiant_score=12),
        ],
    )

    result = run_paper_log(
        logs_root=tmp_path,
        artifact_dir=artifact,
        min_received_at_ns=freeze,
    )
    decisions = _read_decisions(tmp_path)
    favorite_v2 = decisions[
        decisions["strategy_name"] == "paper_gettoplive_kill_mom_favorite_hold_v2"
    ]

    assert result["input_rows"] == 1
    assert result["feature_context_rows"] == 1
    assert set(decisions["received_at_ns"]) == {900_000_000_000}
    assert favorite_v2["signal"].tolist() == [True]


def test_duplicate_snapshots_do_not_duplicate_decisions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        "dota2bot.paper_strategy_logger.load_paper_model_bundle",
        lambda **_: _bundle(),
    )
    artifact = tmp_path / "artifact"
    save_paper_model_bundle(_bundle(), artifact_dir=artifact, frozen_at_ns=0)
    row = _row(received_at_ns=900_000_000_000, game_time_sec=900, radiant_score=12)
    _write_part(tmp_path, "part-1.parquet", [row])
    _write_part(tmp_path, "part-2.parquet", [row])

    result = run_paper_log(logs_root=tmp_path, artifact_dir=artifact, min_received_at_ns=0)

    assert result["input_rows"] == 1
    assert _read_decisions(tmp_path)["decision_id"].is_unique


def test_void_artifact_fails_closed(tmp_path: Path):
    artifact = tmp_path / "artifact"
    save_paper_model_bundle(_bundle(), artifact_dir=artifact, frozen_at_ns=1)
    manifest_path = artifact / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["validation_status"] = "VOID_TECHNICAL"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="validation_status"):
        validate_paper_model_artifact(artifact_dir=artifact)
