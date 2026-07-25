from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from dota2bot import research_promotion
from dota2bot.research_promotion import (
    build_research_manifest,
    collapse_signal_exposures,
    run_historical_assessment,
    summarize_strategies,
)


def _dataset(path: Path, matches: int = 10) -> Path:
    rows = []
    for match in range(matches):
        for side in ["YES", "NO"]:
            rows.append(
                {
                    "match_id": f"m{match:02d}",
                    "received_at_ns": match * 100 + (0 if side == "YES" else 1),
                    "side": side,
                    "settled_win": side == "YES",
                    "ask": 0.50,
                    "book_ask_size": 100,
                    "league_id": f"league-{match % 2}",
                    "strategy_name": "paper_gettoplive_kill_mom_favorite_hold_v2",
                    "signal": True,
                    "current_game_number": 1,
                }
            )
    pd.DataFrame(rows).to_parquet(path, index=False)
    return path


def test_manifest_is_complete_match_chronological_and_hashed(tmp_path: Path):
    source = _dataset(tmp_path / "source.parquet")

    manifest = build_research_manifest(source)

    assert manifest["match_count"] == 10
    assert manifest["tiers"]["development"] == [f"m{i:02d}" for i in range(6)]
    assert manifest["tiers"]["validation"] == ["m06", "m07"]
    assert manifest["tiers"]["lockbox"] == ["m08", "m09"]
    assert len(manifest["source_sha256"]) == 64
    assert all(len(value) == 64 for value in manifest["tier_hashes"].values())


def test_opposite_sides_collapse_to_one_map_exposure():
    decisions = pd.DataFrame(
        [
            {
                "strategy_name": "s1",
                "match_id": "m1",
                "current_game_number": 1,
                "received_at_ns": 1,
                "side": "YES",
                "signal": True,
            },
            {
                "strategy_name": "s1",
                "match_id": "m1",
                "current_game_number": 1,
                "received_at_ns": 2,
                "side": "NO",
                "signal": True,
            },
        ]
    )

    trades = collapse_signal_exposures(decisions)

    assert len(trades) == 1
    assert trades.iloc[0]["side"] == "YES"


def test_no_trade_baseline_is_explicit():
    summaries = summarize_strategies(pd.DataFrame())

    baseline = next(row for row in summaries if row["strategy"] == "no_trade")
    assert baseline["pnl_2c"] == 0.0
    assert baseline["selectable"] is False


def test_failed_validation_never_reads_lockbox(tmp_path: Path, monkeypatch):
    source = _dataset(tmp_path / "source.parquet")
    manifest_path = tmp_path / "manifest.json"
    manifest = build_research_manifest(source)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    loaded: list[set[str]] = []
    real_loader = research_promotion._load_match_rows

    def recording_loader(path, match_ids):
        loaded.append(set(match_ids))
        return real_loader(path, match_ids)

    monkeypatch.setattr(
        research_promotion,
        "_load_match_rows",
        recording_loader,
    )
    monkeypatch.setattr(
        research_promotion,
        "_score_tier",
        lambda training, scoring: pd.DataFrame(),
    )

    result = run_historical_assessment(
        executable_path=source,
        manifest_path=manifest_path,
        result_path=tmp_path / "result.json",
        report_path=tmp_path / "report.md",
        reuse_frozen=False,
    )

    assert result["status"] == "NO_HISTORICAL_CANDIDATE"
    assert result["lockbox_opened"] is False
    assert set(manifest["tiers"]["lockbox"]) not in loaded
    assert loaded == [
        set(manifest["tiers"]["development"]),
        set(manifest["tiers"]["validation"]),
    ]


def test_frozen_result_reuses_matching_source_and_code(tmp_path: Path, monkeypatch):
    source = _dataset(tmp_path / "source.parquet")
    manifest_path = tmp_path / "manifest.json"
    result_path = tmp_path / "result.json"
    monkeypatch.setattr(
        research_promotion,
        "_score_tier",
        lambda training, scoring: pd.DataFrame(),
    )
    first = run_historical_assessment(
        executable_path=source,
        manifest_path=manifest_path,
        result_path=result_path,
        report_path=tmp_path / "report.md",
        reuse_frozen=False,
    )
    monkeypatch.setattr(
        research_promotion,
        "_score_tier",
        lambda *_: (_ for _ in ()).throw(AssertionError("must reuse frozen")),
    )

    second = run_historical_assessment(
        executable_path=source,
        manifest_path=manifest_path,
        result_path=result_path,
        report_path=tmp_path / "report.md",
        reuse_frozen=True,
    )

    assert second == first
