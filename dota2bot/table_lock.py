"""Cross-process locks for live parquet table directories."""

from __future__ import annotations

import fcntl
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


def table_lock_path(table_dir: Path) -> Path:
    """Return a stable lock path that is outside readers' parquet globs."""
    return table_dir.parent / f".{table_dir.name}.lock"


@contextmanager
def table_lock(table_dir: Path, *, exclusive: bool) -> Iterator[None]:
    """Lock a table while discovering, reading, writing, or compacting files.

    Ordinary readers and append-only writers use shared locks. Compaction uses
    an exclusive lock so its source-file snapshot, publish, and cleanup are one
    atomic operation relative to live processes.
    """
    table_dir.parent.mkdir(parents=True, exist_ok=True)
    lock_path = table_lock_path(table_dir)
    with lock_path.open("a+b") as handle:
        mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        fcntl.flock(handle.fileno(), mode)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
