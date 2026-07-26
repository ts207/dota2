"""Comparable wall and monotonic receive timestamps for live research feeds."""

from __future__ import annotations

import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


LINUX_BOOT_ID_PATH = Path("/proc/sys/kernel/random/boot_id")


@dataclass(frozen=True)
class ReceiveTime:
    """One local observation timestamp captured from both system clocks.

    ``monotonic_ns`` is suitable for causal ordering and latency calculations.
    It is comparable across processes only while ``clock_id`` is identical.
    Wall time remains useful for UTC reporting but is never the fallback for
    subsecond research.
    """

    wall_ns: int
    monotonic_ns: int
    clock_id: str | None


def capture_receive_time() -> ReceiveTime:
    """Capture the monotonic clock first so scheduler delay cannot invert events."""
    monotonic_ns = time.monotonic_ns()
    wall_ns = time.time_ns()
    return ReceiveTime(
        wall_ns=wall_ns,
        monotonic_ns=monotonic_ns,
        clock_id=monotonic_clock_id(),
    )


@lru_cache(maxsize=1)
def monotonic_clock_id() -> str | None:
    """Return the Linux boot ID that scopes ``CLOCK_MONOTONIC`` values.

    Returning ``None`` is deliberate on unsupported systems. Downstream
    reaction and queue research fails closed instead of comparing timestamps
    that may come from different monotonic clock epochs.
    """
    try:
        value = LINUX_BOOT_ID_PATH.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return value or None
