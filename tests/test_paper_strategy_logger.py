from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dota2bot.decision_reports import first_global_signal_trades, first_signal_trades, run_report_decisions, run_settle_decisions
from dota2bot.paper_strategy_logger import (
    PAPER_DECISION_MODEL_SPECS,
    PAPER_MODEL_SPECS,
    PaperModelBundle,
    add_model_scores,
    load_paper_model_bundle,
    run_paper_log,
    run_paper_log_loop,
    save_paper_model_bundle,
    score_paper_decisions,
    strategy_filter_mask,
    validate_paper_model_artifact,
)
from dota2bot.schemas import DECISION_COLUMNS, SIDE_SNAPSHOT_COLUMNS
from dota2bot.strategy_contract import (
    ACTIVE_MARKET_ANCHOR_ELIGIBILITY_MODE,
    ACTIVE_MARKET_ANCHOR_MODEL_VERSION,
    ACTIVE_MARKET_ANCHOR_SPECS,
    BENCHMARK_MARKET_ANCHOR_SPECS,
    CONTROL_MARKET_ANCHOR_SPECS,
    MOMENTUM_SHADOW_MARKET_ANCHOR_SPECS,
    PAPER_DECISION_SPECS,
    PAPER_MARKET_ANCHOR_SPECS,
    PAPER_RULE_SPECS,
)


class FixedProbModel:
    def __init__(self, probability: float):
        self.probability = probability

    def predict_proba(self, frame: pd.DataFrame):
        return np.array([[1.0 - self.probability, self.probability] for _ in range(len(frame))])


def test_score_paper_decisions_logs_paper_validation_suite():
    frame = pd.DataFrame([_side_row()])
    bundle = PaperModelBundle(
        models={spec.model_name: (FixedProbModel(0.75), ["book_best_ask"]) for spec in PAPER_MODEL_SPECS},
        specs=PAPER_MODEL_SPECS,
        training_cutoff="2026-06-24T00:00:00+00:00",
    )

    decisions = score_paper_decisions(frame, bundle)

    assert list(decisions.columns) == DECISION_COLUMNS
    assert len(decisions) == len(PAPER_DECISION_MODEL_SPECS)
    assert decisions.set_index("model_name")["signal"].to_dict() == {
        "winprob_logistic_evfilter": False,
        "market_momentum_logistic": True,
        "market_gettoplive_logistic": True,
        "market_only_logistic": True,
        "gettoplive_kill_mom_favorite_hold_rule": False,
        "gettoplive_kill_mom_benchmark_confirm_rule": False,
    }
    assert set(decisions["model_name"]) == {spec.model_name for spec in PAPER_DECISION_MODEL_SPECS}
    assert decisions.loc[decisions["signal"].fillna(False), "signal_group"].unique().tolist() == ["benchmark_and_control"]
    assert decisions["entry_threshold"].notna().all()


def test_paper_specs_use_active_strategy_contract():
    assert PAPER_MODEL_SPECS == list(PAPER_MARKET_ANCHOR_SPECS)
    assert PAPER_DECISION_MODEL_SPECS == list(PAPER_DECISION_SPECS)
    assert len(PAPER_MODEL_SPECS) == 5
    assert len(PAPER_RULE_SPECS) == 6
    assert PAPER_MODEL_SPECS[0].model_name == "winprob_logistic_evfilter"
    assert PAPER_MODEL_SPECS[0].entry_threshold == 0.05
    assert PAPER_MODEL_SPECS[0].score_kind == "win_prob_2c"
    assert PAPER_MODEL_SPECS[0].market_scopes == ("map_winner_explicit", "series_decider_equivalent")
    assert PAPER_MODEL_SPECS[0].min_ask == 0.20
    assert PAPER_MODEL_SPECS[0].max_ask == 0.50
    assert PAPER_MODEL_SPECS[0].min_game_time_sec == 900
    assert PAPER_MODEL_SPECS[0].min_side_mom_100 == 0.0
    active_end = len(ACTIVE_MARKET_ANCHOR_SPECS)
    momentum_end = active_end + len(MOMENTUM_SHADOW_MARKET_ANCHOR_SPECS)
    benchmark_end = momentum_end + len(BENCHMARK_MARKET_ANCHOR_SPECS)
    assert list(PAPER_MODEL_SPECS[:active_end]) == list(ACTIVE_MARKET_ANCHOR_SPECS)
    assert list(PAPER_MODEL_SPECS[active_end:momentum_end]) == list(MOMENTUM_SHADOW_MARKET_ANCHOR_SPECS)
    assert list(PAPER_MODEL_SPECS[momentum_end:benchmark_end]) == list(BENCHMARK_MARKET_ANCHOR_SPECS)
    assert list(PAPER_MODEL_SPECS[-len(CONTROL_MARKET_ANCHOR_SPECS) :]) == list(CONTROL_MARKET_ANCHOR_SPECS)
    assert MOMENTUM_SHADOW_MARKET_ANCHOR_SPECS[0].model_name == "market_momentum_logistic"
    assert BENCHMARK_MARKET_ANCHOR_SPECS[0].model_name == "market_gettoplive_logistic"
    rule = PAPER_RULE_SPECS[0]
    assert rule.model_name == "gettoplive_kill_mom_favorite_hold_rule"
    assert rule.strategy_name == "paper_gettoplive_kill_mom_favorite_hold_v1"
    assert rule.candidate_group == "gettoplive_candidate"
    assert rule.score_kind == "rule_binary"
    assert rule.min_ask == 0.50
    assert rule.max_ask == 0.80
    assert rule.min_side_kill_mom == 1.0
    assert rule.max_source_update_age_sec == 5.0
    assert rule.deterministic_rule is True
    assert ACTIVE_MARKET_ANCHOR_MODEL_VERSION == "winprob_evfilter_paper_v1_mapequiv_ask20_50_e05_gt900_mom100nonneg"
    assert ACTIVE_MARKET_ANCHOR_ELIGIBILITY_MODE == "live_executable"


def test_win_prob_2c_edge_subtracts_ask_and_two_cent_cost():
    frame = pd.DataFrame({"book_best_ask": [0.50]})
    scored = add_model_scores(frame, FixedProbModel(0.75), ["book_best_ask"], score_kind="win_prob_2c")

    assert scored.loc[0, "fair_prob"] == 0.75
    assert scored.loc[0, "edge"] == pytest.approx(0.23)


def test_active_strategy_filter_requires_game_time_900():
    spec = ACTIVE_MARKET_ANCHOR_SPECS[0]
    frame = pd.DataFrame(
        {
            "market_scope": ["map_winner_explicit", "map_winner_explicit"],
            "book_best_ask": [0.40, 0.40],
            "game_time_sec": [899, 900],
            "side_mom_100": [0, 0],
        }
    )

    mask = strategy_filter_mask(frame, spec)

    assert mask.tolist() == [False, True]


def test_active_strategy_filter_requires_nonnegative_mom100():
    spec = ACTIVE_MARKET_ANCHOR_SPECS[0]
    frame = pd.DataFrame(
        {
            "market_scope": ["map_winner_explicit", "map_winner_explicit", "map_winner_explicit"],
            "book_best_ask": [0.40, 0.40, 0.40],
            "game_time_sec": [900, 900, 900],
            "side_mom_100": [-1, 0, 1],
        }
    )

    mask = strategy_filter_mask(frame, spec)

    assert mask.tolist() == [False, True, True]


def test_gettoplive_rule_signals_fresh_kill_momentum_favorite():
    first = _side_row(received_at_ns=100, game_time_sec=800, ask=0.60, radiant_score=10, dire_score=10)
    second = _side_row(received_at_ns=200, game_time_sec=900, ask=0.60, radiant_score=12, dire_score=10)
    bundle = PaperModelBundle(
        models={spec.model_name: (FixedProbModel(0.75), ["book_best_ask"]) for spec in PAPER_MODEL_SPECS},
        specs=PAPER_MODEL_SPECS,
        training_cutoff="2026-06-24T00:00:00+00:00",
    )

    decisions = score_paper_decisions(pd.DataFrame([first, second]), bundle)
    rule = decisions[decisions["strategy_name"] == "paper_gettoplive_kill_mom_favorite_hold_v1"].sort_values("received_at_ns")

    assert rule["signal"].tolist() == [False, True]
    assert rule.iloc[1]["strategy_name"] == "paper_gettoplive_kill_mom_favorite_hold_v1"
    assert rule.iloc[1]["candidate_group"] == "gettoplive_candidate"
    assert rule.iloc[1]["edge"] == 1.0
    assert rule.iloc[1]["side_kill_mom"] == pytest.approx(2.0)


def test_default_paper_gate_requires_live_executable_snapshot():
    row = _side_row()
    row["executable_snapshot"] = False
    row["quality_reason"] = "small_ask_size"
    bundle = PaperModelBundle(
        models={spec.model_name: (FixedProbModel(0.75), ["book_best_ask"]) for spec in PAPER_MODEL_SPECS},
        specs=PAPER_MODEL_SPECS,
        training_cutoff="2026-06-24T00:00:00+00:00",
    )

    default_gate = score_paper_decisions(pd.DataFrame([row]), bundle)

    assert not default_gate["signal"].any()
    assert set(default_gate["reason"]) == {"small_ask_size"}
    with pytest.raises(ValueError, match="unknown eligibility_mode"):
        score_paper_decisions(pd.DataFrame([row]), bundle, eligibility_mode="research")


def test_settle_decisions_fills_pnl_from_settled_side_rows(tmp_path: Path):
    decisions = pd.DataFrame([{col: None for col in DECISION_COLUMNS}])
    decisions.loc[0, ["decision_id", "strategy_name", "model_name", "match_id", "market_id", "token_id", "received_at_ns", "ask", "signal"]] = [
        "d1",
        "paper_market_momentum",
        "market_momentum_logistic",
        "m1",
        "mk1",
        "tok1",
        1000,
        0.40,
        True,
    ]
    decision_dir = tmp_path / "strategy_decisions"
    decision_dir.mkdir()
    decisions.to_parquet(decision_dir / "part.parquet", index=False)

    side = pd.DataFrame([{col: None for col in SIDE_SNAPSHOT_COLUMNS}])
    side.loc[0, ["match_id", "market_id", "token_id", "received_at_ns", "settled_win"]] = [
        "m1",
        "mk1",
        "tok1",
        1000,
        True,
    ]
    side_dir = tmp_path / "live_settled_side_snapshots"
    side_dir.mkdir()
    side.to_parquet(side_dir / "latest.parquet", index=False)

    result = run_settle_decisions(logs_root=tmp_path)
    settled = pd.read_parquet(tmp_path / "settled_strategy_decisions" / "latest.parquet")

    assert result["settled_signal_rows"] == 1
    assert bool(settled.loc[0, "settled_win"]) is True
    assert settled.loc[0, "paper_pnl_per_share"] == 0.60
    assert settled.loc[0, "pnl_slip_1c"] == 0.59


def test_settle_decisions_handles_no_settled_signals(tmp_path: Path):
    decisions = pd.DataFrame([{col: None for col in DECISION_COLUMNS}])
    decisions.loc[0, ["decision_id", "strategy_name", "model_name", "match_id", "market_id", "token_id", "received_at_ns", "ask", "signal"]] = [
        "d1",
        "paper_market_momentum",
        "market_momentum_logistic",
        "m1",
        "mk1",
        "tok1",
        1000,
        0.40,
        True,
    ]
    decision_dir = tmp_path / "forward_strategy_decisions"
    decision_dir.mkdir()
    decisions.to_parquet(decision_dir / "part.parquet", index=False)
    side_dir = tmp_path / "live_settled_side_snapshots"
    side_dir.mkdir()
    pd.DataFrame([{col: None for col in SIDE_SNAPSHOT_COLUMNS}]).to_parquet(side_dir / "latest.parquet", index=False)

    result = run_settle_decisions(
        logs_root=tmp_path,
        decisions_name="forward_strategy_decisions",
        output_name="forward_settled_strategy_decisions",
    )

    assert result["decision_rows"] == 1
    assert result["settled_signal_rows"] == 0


def test_report_decisions_summarizes_model_and_signal_group(tmp_path: Path):
    decisions = pd.DataFrame([{col: None for col in DECISION_COLUMNS} for _ in range(2)])
    decisions["model_name"] = ["market_momentum_logistic", "market_momentum_logistic"]
    decisions["match_id"] = ["m1", "m2"]
    decisions["current_game_number"] = [1, 1]
    decisions["signal"] = [True, True]
    decisions["settled_win"] = [True, False]
    decisions["ask"] = [0.40, 0.30]
    decisions["paper_pnl_per_share"] = [0.60, -0.30]
    decisions["pnl_slip_1c"] = [0.59, -0.31]
    decisions["pnl_slip_2c"] = [0.58, -0.32]
    decisions["signal_group"] = ["momentum_only", "momentum_only"]
    decisions["canonical_exposure_id"] = ["m1::1::YES", "m2::1::NO"]
    out_dir = tmp_path / "settled_strategy_decisions"
    out_dir.mkdir()
    decisions.to_parquet(out_dir / "latest.parquet", index=False)

    report = run_report_decisions(logs_root=tmp_path)

    assert "market_momentum_logistic" in report
    assert "momentum_only" in report
    assert "+0.2800" in report
    assert "Global Exposure" in report


def test_report_global_exposure_excludes_control_models(tmp_path: Path):
    decisions = pd.DataFrame([{col: None for col in DECISION_COLUMNS} for _ in range(2)])
    decisions["decision_id"] = ["control_first", "primary_second"]
    decisions["model_name"] = ["market_only_logistic", "winprob_logistic_evfilter"]
    decisions["candidate_group"] = ["control", "primary"]
    decisions["match_id"] = ["m1", "m1"]
    decisions["current_game_number"] = [1, 1]
    decisions["received_at_ns"] = [100, 200]
    decisions["signal"] = [True, True]
    decisions["settled_win"] = [False, True]
    decisions["ask"] = [0.30, 0.40]
    decisions["paper_pnl_per_share"] = [-0.30, 0.60]
    decisions["pnl_slip_1c"] = [-0.31, 0.59]
    decisions["pnl_slip_2c"] = [-0.32, 0.58]
    out_dir = tmp_path / "settled_strategy_decisions"
    out_dir.mkdir()
    decisions.to_parquet(out_dir / "latest.parquet", index=False)

    summary = run_report_decisions(logs_root=tmp_path, output_format="json")

    assert '"global_trade_rows": 1' in summary
    assert '"pnl_slip_2c": 0.58' in summary
    assert '"trade_rows": 2' in summary


def test_global_exposure_tie_break_prefers_primary_over_benchmark():
    decisions = pd.DataFrame([{col: None for col in DECISION_COLUMNS} for _ in range(2)])
    decisions["decision_id"] = ["benchmark", "primary"]
    decisions["model_name"] = ["market_gettoplive_logistic", "winprob_logistic_evfilter"]
    decisions["candidate_group"] = ["benchmark", "primary"]
    decisions["match_id"] = ["m1", "m1"]
    decisions["current_game_number"] = [1, 1]
    decisions["received_at_ns"] = [100, 100]
    decisions["signal"] = [True, True]

    trades = first_global_signal_trades(decisions)

    assert trades["decision_id"].tolist() == ["primary"]


def test_first_signal_trades_dedupes_opposite_sides_per_model_map():
    decisions = pd.DataFrame([{col: None for col in DECISION_COLUMNS} for _ in range(3)])
    decisions["decision_id"] = ["d1", "d2", "d3"]
    decisions["model_name"] = ["m", "m", "m"]
    decisions["match_id"] = ["match1", "match1", "match1"]
    decisions["current_game_number"] = [1, 1, 2]
    decisions["side"] = ["YES", "NO", "YES"]
    decisions["canonical_exposure_id"] = ["match1::1::YES", "match1::1::NO", "match1::2::YES"]
    decisions["received_at_ns"] = [100, 200, 300]
    decisions["signal"] = [True, True, True]

    trades = first_signal_trades(decisions)

    assert trades["decision_id"].tolist() == ["d1", "d3"]


def test_run_paper_log_respects_min_received_at_ns(tmp_path: Path, monkeypatch):
    live_dir = tmp_path / "live_side_snapshots"
    live_dir.mkdir()
    pd.DataFrame([_side_row(received_at_ns=100), _side_row(received_at_ns=200)]).to_parquet(
        live_dir / "part.parquet",
        index=False,
    )
    bundle = PaperModelBundle(
        models={spec.model_name: (FixedProbModel(0.75), ["book_best_ask"]) for spec in PAPER_MODEL_SPECS},
        specs=PAPER_MODEL_SPECS,
        training_cutoff="2026-06-24T00:00:00+00:00",
    )
    monkeypatch.setattr("dota2bot.paper_strategy_logger.load_paper_model_bundle", lambda **_: bundle)

    result = run_paper_log(logs_root=tmp_path, artifact_dir=tmp_path / "artifact", min_received_at_ns=200)
    decisions = pd.read_parquet(next((tmp_path / "strategy_decisions").glob("*.parquet")))

    assert result["input_rows"] == 1
    assert set(decisions["received_at_ns"]) == {200}


def test_run_paper_log_refuses_full_rescore_into_existing_ledger(tmp_path: Path, monkeypatch):
    live_dir = tmp_path / "live_side_snapshots"
    live_dir.mkdir()
    pd.DataFrame([_side_row(received_at_ns=100)]).to_parquet(live_dir / "part.parquet", index=False)
    out_dir = tmp_path / "strategy_decisions"
    out_dir.mkdir()
    pd.DataFrame([{col: None for col in DECISION_COLUMNS}]).to_parquet(out_dir / "part-old.parquet", index=False)
    bundle = PaperModelBundle(
        models={spec.model_name: (FixedProbModel(0.75), ["book_best_ask"]) for spec in PAPER_MODEL_SPECS},
        specs=PAPER_MODEL_SPECS,
        training_cutoff="2026-06-24T00:00:00+00:00",
    )
    monkeypatch.setattr("dota2bot.paper_strategy_logger.load_paper_model_bundle", lambda **_: bundle)

    with pytest.raises(ValueError, match="refusing full paper-log rescore"):
        run_paper_log(logs_root=tmp_path, artifact_dir=tmp_path / "artifact")


def test_force_full_rescore_dedupes_against_all_existing_parts(tmp_path: Path, monkeypatch):
    live_dir = tmp_path / "live_side_snapshots"
    live_dir.mkdir()
    pd.DataFrame([_side_row(received_at_ns=100)]).to_parquet(live_dir / "part.parquet", index=False)
    bundle = PaperModelBundle(
        models={spec.model_name: (FixedProbModel(0.75), ["book_best_ask"]) for spec in PAPER_MODEL_SPECS},
        specs=PAPER_MODEL_SPECS,
        training_cutoff="2026-06-24T00:00:00+00:00",
    )
    monkeypatch.setattr("dota2bot.paper_strategy_logger.load_paper_model_bundle", lambda **_: bundle)

    artifact_dir = tmp_path / "artifact"
    first = run_paper_log(logs_root=tmp_path, artifact_dir=artifact_dir, force_full_rescore=True)
    second = run_paper_log(logs_root=tmp_path, artifact_dir=artifact_dir, force_full_rescore=True)

    assert first["written_rows"] == len(PAPER_DECISION_MODEL_SPECS)
    assert second["written_rows"] == 0
    assert second["skipped_existing_rows"] == len(PAPER_DECISION_MODEL_SPECS)


def test_save_and_load_paper_model_bundle_round_trips(tmp_path: Path):
    bundle = PaperModelBundle(
        models={spec.model_name: (FixedProbModel(0.75), ["book_best_ask"]) for spec in PAPER_MODEL_SPECS},
        specs=PAPER_MODEL_SPECS,
        training_cutoff="2026-06-24T00:00:00+00:00",
    )

    result = save_paper_model_bundle(bundle, artifact_dir=tmp_path / "artifact")
    loaded = load_paper_model_bundle(artifact_dir=tmp_path / "artifact")

    assert Path(result["bundle_path"]).exists()
    assert Path(result["manifest_path"]).exists()
    assert loaded.model_version == bundle.model_version
    assert loaded.specs == bundle.specs
    manifest = json.loads(Path(result["manifest_path"]).read_text(encoding="utf-8"))
    assert isinstance(manifest["frozen_at_ns"], int)


def test_validate_paper_model_artifact_checks_manifest_contract(tmp_path: Path):
    bundle = PaperModelBundle(
        models={spec.model_name: (FixedProbModel(0.75), ["book_best_ask"]) for spec in PAPER_MODEL_SPECS},
        specs=PAPER_MODEL_SPECS,
        training_cutoff="2026-06-24T00:00:00+00:00",
    )
    artifact_dir = tmp_path / "artifact"
    save_paper_model_bundle(bundle, artifact_dir=artifact_dir)

    result = validate_paper_model_artifact(artifact_dir=artifact_dir)

    assert result["valid"] is True
    assert result["model_version"] == ACTIVE_MARKET_ANCHOR_MODEL_VERSION

    manifest_path = artifact_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["model_version"] = "stale"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="model_version"):
        validate_paper_model_artifact(artifact_dir=artifact_dir)

    save_paper_model_bundle(bundle, artifact_dir=artifact_dir)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.pop("frozen_at_ns", None)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="missing frozen_at_ns"):
        validate_paper_model_artifact(artifact_dir=artifact_dir)


def test_run_paper_log_refuses_rows_before_manifest_freeze(tmp_path: Path):
    live_dir = tmp_path / "live_side_snapshots"
    live_dir.mkdir()
    pd.DataFrame([_side_row(received_at_ns=100)]).to_parquet(live_dir / "part.parquet", index=False)
    bundle = PaperModelBundle(
        models={spec.model_name: (FixedProbModel(0.75), ["book_best_ask"]) for spec in PAPER_MODEL_SPECS},
        specs=PAPER_MODEL_SPECS,
        training_cutoff="2026-06-24T00:00:00+00:00",
    )
    artifact_dir = tmp_path / "artifact"
    save_paper_model_bundle(bundle, artifact_dir=artifact_dir, frozen_at_ns=200)

    with pytest.raises(ValueError, match="pre-freeze rows"):
        run_paper_log(logs_root=tmp_path, artifact_dir=artifact_dir)


def test_research_rescore_writes_prefreeze_rows_under_research_only(tmp_path: Path):
    live_dir = tmp_path / "live_side_snapshots"
    live_dir.mkdir()
    pd.DataFrame([_side_row(received_at_ns=100)]).to_parquet(live_dir / "part.parquet", index=False)
    bundle = PaperModelBundle(
        models={spec.model_name: (FixedProbModel(0.75), ["book_best_ask"]) for spec in PAPER_MODEL_SPECS},
        specs=PAPER_MODEL_SPECS,
        training_cutoff="2026-06-24T00:00:00+00:00",
    )
    artifact_dir = tmp_path / "artifact"
    save_paper_model_bundle(bundle, artifact_dir=artifact_dir, frozen_at_ns=200)

    result = run_paper_log(logs_root=tmp_path, artifact_dir=artifact_dir, research_rescore=True)

    assert result["research_rescore"] is True
    assert result["output_name"] == "research_only/strategy_decisions"
    assert (tmp_path / "research_only" / "strategy_decisions").exists()
    assert not (tmp_path / "strategy_decisions").exists()


def test_paper_log_loop_seeds_watermark_from_freeze_when_ledger_is_archived(tmp_path: Path, monkeypatch):
    """Archiving the ledger for a clock reset must not crash the loop.

    `run_paper_log_loop` seeds its watermark from the existing ledger. With the
    ledger archived that is None, so the loop would read the entire snapshot
    history, every row of which predates the freeze, and raise on every cycle.
    """
    live_dir = tmp_path / "live_side_snapshots"
    live_dir.mkdir()
    pd.DataFrame([_side_row(received_at_ns=100)]).to_parquet(live_dir / "part.parquet", index=False)
    bundle = PaperModelBundle(
        models={spec.model_name: (FixedProbModel(0.75), ["book_best_ask"]) for spec in PAPER_MODEL_SPECS},
        specs=PAPER_MODEL_SPECS,
        training_cutoff="2026-06-24T00:00:00+00:00",
    )
    artifact_dir = tmp_path / "artifact"
    save_paper_model_bundle(bundle, artifact_dir=artifact_dir, frozen_at_ns=200)

    seen: list[dict] = []

    def _capture(**kwargs):
        seen.append(kwargs)
        raise StopIteration  # break out of the infinite loop after one tick

    monkeypatch.setattr("dota2bot.paper_strategy_logger.run_paper_log", _capture)

    with pytest.raises(StopIteration):
        run_paper_log_loop(logs_root=tmp_path, artifact_dir=artifact_dir, interval_sec=0)

    assert seen[0]["min_received_at_ns"] == 200, "loop must resume at the freeze instant, not from row zero"


def _side_row(
    received_at_ns: int = 1000,
    *,
    game_time_sec: int = 900,
    ask: float = 0.50,
    radiant_score: int = 20,
    dire_score: int = 15,
) -> dict:
    row = {col: None for col in SIDE_SNAPSHOT_COLUMNS}
    row.update(
        {
            "match_id": "m1",
            "market_id": "mk1",
            "label_market_bucket": "MAP_WINNER",
            "market_scope": "map_winner_explicit",
            "current_game_number": 1,
            "token_id": "tok1",
            "side": "YES",
            "received_at_utc": "2026-06-24T00:00:00+00:00",
            "received_at_ns": received_at_ns,
            "game_time_sec": game_time_sec,
            "book_received_at_ns": 900,
            "book_age_ms": 1000.0,
            "book_best_bid": 0.49,
            "book_best_ask": ask,
            "book_ask_size": 200.0,
            "book_spread": 0.01,
            "executable_snapshot": True,
            "quality_reason": "ok",
            "side_is_radiant": True,
            "radiant_lead": 5000,
            "net_worth_diff": 5000,
            "radiant_score": radiant_score,
            "dire_score": dire_score,
            "source_update_age_sec": 0.0,
            "building_state": None,
            "tower_state": None,
        }
    )
    return row

def test_benchmark_confirm_uses_prior_persisted_signals(tmp_path: Path, monkeypatch):
    from dota2bot.paper_strategy_logger import PaperModelBundle, score_paper_decisions, PaperModelSpec, PAPER_MODEL_SPECS
    bundle = PaperModelBundle(
        models={spec.model_name: (FixedProbModel(0.75), ["book_best_ask"]) for spec in PAPER_MODEL_SPECS},
        specs=PAPER_MODEL_SPECS,
        training_cutoff="2026-06-24T00:00:00+00:00",
    )
    
    # The candidate needs momentum. Supply two rows.
    first = _side_row(received_at_ns=900, game_time_sec=800, ask=0.60, radiant_score=10, dire_score=10)
    first["canonical_exposure_id"] = "m1::1::YES"
    candidate = _side_row(received_at_ns=1000, game_time_sec=900, ask=0.60, radiant_score=12, dire_score=10)
    candidate["canonical_exposure_id"] = "m1::1::YES"
    
    # We supply a prior benchmark signal at received_at_ns = 900 (valid because within 300s).
    prior = pd.DataFrame([{
        "canonical_exposure_id": "m1::1::YES",
        "received_at_ns": 900
    }])
    
    decisions = score_paper_decisions(pd.DataFrame([first, candidate]), bundle, prior_benchmark_signals=prior)
    rule = decisions[decisions["strategy_name"] == "paper_gettoplive_kill_mom_benchmark_confirm_shadow_v1"].sort_values("received_at_ns")
    assert rule["signal"].tolist() == [False, True]


def test_benchmark_confirm_does_not_use_future_signal(tmp_path: Path, monkeypatch):
    from dota2bot.paper_strategy_logger import PaperModelBundle, score_paper_decisions, PaperModelSpec, PAPER_MODEL_SPECS
    bundle = PaperModelBundle(
        models={spec.model_name: (FixedProbModel(0.75), ["book_best_ask"]) for spec in PAPER_MODEL_SPECS},
        specs=PAPER_MODEL_SPECS,
        training_cutoff="2026-06-24T00:00:00+00:00",
    )
    
    # The candidate needs momentum. Supply two rows.
    first = _side_row(received_at_ns=900, game_time_sec=800, ask=0.60, radiant_score=10, dire_score=10)
    first["canonical_exposure_id"] = "m1::1::YES"
    candidate = _side_row(received_at_ns=1000, game_time_sec=900, ask=0.60, radiant_score=12, dire_score=10)
    candidate["canonical_exposure_id"] = "m1::1::YES"
    
    # Future signal at 1001. Should be invalid.
    prior = pd.DataFrame([{
        "canonical_exposure_id": "m1::1::YES",
        "received_at_ns": 1001
    }])
    
    decisions = score_paper_decisions(pd.DataFrame([first, candidate]), bundle, prior_benchmark_signals=prior)
    rule = decisions[decisions["strategy_name"] == "paper_gettoplive_kill_mom_benchmark_confirm_shadow_v1"].sort_values("received_at_ns")
    assert rule["signal"].tolist() == [False, False]


def test_benchmark_confirm_uses_canonical_exposure_id_not_map_exposure_id(tmp_path: Path, monkeypatch):
    from dota2bot.paper_strategy_logger import PaperModelBundle, score_paper_decisions, PaperModelSpec, PAPER_MODEL_SPECS
    bundle = PaperModelBundle(
        models={spec.model_name: (FixedProbModel(0.75), ["book_best_ask"]) for spec in PAPER_MODEL_SPECS},
        specs=PAPER_MODEL_SPECS,
        training_cutoff="2026-06-24T00:00:00+00:00",
    )
    
    # The candidate needs momentum. Supply two rows.
    first = _side_row(received_at_ns=900, game_time_sec=800, ask=0.60, radiant_score=10, dire_score=10)
    first["canonical_exposure_id"] = "m1::1::YES"
    first["map_exposure_id"] = "different::1"
    
    candidate = _side_row(received_at_ns=1000, game_time_sec=900, ask=0.60, radiant_score=12, dire_score=10)
    candidate["canonical_exposure_id"] = "m1::1::YES"
    # Set map_exposure_id to something DIFFERENT. If logic uses map_exposure_id, it will fail to match.
    candidate["map_exposure_id"] = "different::1"
    
    prior = pd.DataFrame([{
        "canonical_exposure_id": "m1::1::YES",
        "received_at_ns": 900
    }])
    
    decisions = score_paper_decisions(pd.DataFrame([first, candidate]), bundle, prior_benchmark_signals=prior)
    rule = decisions[decisions["strategy_name"] == "paper_gettoplive_kill_mom_benchmark_confirm_shadow_v1"].sort_values("received_at_ns")
    assert rule["signal"].tolist() == [False, True]
