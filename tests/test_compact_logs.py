from __future__ import annotations

from pathlib import Path

import pandas as pd

from scripts.compact_logs import compact_dir


def test_compaction_preserves_exact_locked_source_snapshot(tmp_path: Path):
    table = tmp_path / "live_health"
    table.mkdir()
    pd.DataFrame([{"row_id": 1}]).to_parquet(table / "part-1.parquet", index=False)
    pd.DataFrame([{"row_id": 2}]).to_parquet(table / "part-2.parquet", index=False)

    result = compact_dir(table, dry_run=False, min_files=2)

    parts = list(table.glob("part-*.parquet"))
    assert result["files_before"] == 2
    assert result["files_after"] == 1
    assert len(parts) == 1
    assert sorted(pd.read_parquet(parts[0])["row_id"].tolist()) == [1, 2]
    assert not list(table.glob("*.tmp"))


def test_compaction_does_not_touch_non_source_files(tmp_path: Path):
    table = tmp_path / "live_health"
    table.mkdir()
    pd.DataFrame([{"row_id": 1}]).to_parquet(table / "part-1.parquet", index=False)
    pd.DataFrame([{"row_id": 2}]).to_parquet(table / "part-2.parquet", index=False)
    pd.DataFrame([{"row_id": 99}]).to_parquet(table / "latest.parquet", index=False)

    compact_dir(table, dry_run=False, min_files=2)

    assert pd.read_parquet(table / "latest.parquet")["row_id"].tolist() == [99]
