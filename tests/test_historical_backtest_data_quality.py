from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest


ROOT = Path(__file__).resolve().parents[1]
HIST = ROOT / "logs" / "research_only" / "historical"


def _require(path: Path) -> Path:
    if not path.exists():
        pytest.skip(f"missing historical artifact: {path}")
    return path


def test_exact_historical_scripts_fail_closed() -> None:
    for script in ("research/build_historical_dataset.py", "research/test_kill_mom_historical.py"):
        result = subprocess.run(
            [sys.executable, script],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        output = result.stdout + result.stderr
        assert result.returncode != 0
        assert "VOIDED" in output
        assert "HISTORICAL_KILL_MOMENTUM_VERDICT.md" in output


def test_coarse_historical_snapshot_schema_and_grain() -> None:
    path = _require(HIST / "coarse_kill_dominance" / "snapshots.parquet")
    df = pd.read_parquet(path)
    required = {
        "match_id",
        "leg",
        "side_is_radiant",
        "wall_time",
        "day",
        "opendota_start_time",
        "duration",
        "feature_game_time_sec",
        "historical_price",
        "side_kills_window",
        "opp_kills_window",
        "side_kill_dominance",
        "signal",
        "settled_win",
        "leagueid",
        "game_number",
    }
    assert required.issubset(df.columns)
    assert df[list(required)].notna().all().all()
    assert not df.duplicated(["match_id", "leg", "wall_time"]).any()
    assert df["historical_price"].between(0.50, 0.80).all()
    assert (df["feature_game_time_sec"] >= 600).all()
    assert (df["feature_game_time_sec"] <= df["duration"]).all()


def test_coarse_historical_first_signal_schema_and_grain() -> None:
    path = _require(HIST / "coarse_kill_dominance" / "first_signal_by_exposure.parquet")
    df = pd.read_parquet(path)
    assert not df.empty
    assert not df.duplicated(["match_id", "leg"]).any()
    assert df["signal"].eq(True).all()
    assert df["historical_price"].between(0.50, 0.80).all()


def test_coarse_historical_report_is_research_only() -> None:
    report = _require(HIST / "coarse_kill_dominance" / "report.md")
    text = report.read_text(encoding="utf-8").lower()
    assert "research-only" in text
    assert "not the exact 100-second live rule" in text
    assert "not executable pnl" in text


def test_historical_quality_reports_exist_after_audit() -> None:
    for name in (
        "data_inventory.json",
        "data_quality_summary.md",
        "join_quality_report.md",
        "join_rejects.parquet",
        "join_quality_metrics.json",
        "match_detail_quality_report.md",
        "match_detail_rejects.parquet",
        "match_detail_quality_metrics.json",
        "price_quality_report.md",
        "price_rejects.parquet",
        "price_quality_metrics.json",
    ):
        _require(HIST / name)
