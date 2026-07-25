"""Small repo-local supervisor for the paper-validation runtime loops."""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Ensure all background trading loops run at the lowest possible CPU priority
# so they never cause frame drops or stuttering when gaming on this machine.
try:
    os.nice(19)
except AttributeError:
    pass

from .paper_strategy_logger import DEFAULT_MODEL_ARTIFACT_DIR, validate_paper_model_artifact
from .paper_exit_logger import DEFAULT_OUTPUT_NAME as DEFAULT_EXIT_OUTPUT_NAME
from .strategy_contract import ACTIVE_PAPER_DECISIONS_NAME, ACTIVE_SETTLED_PAPER_DECISIONS_NAME
from .strategy_contract import EXECUTION_MODE_RESEARCH_ONLY, SYSTEM_EXECUTION_MODE
from .table_lock import table_lock


#: A live table that has not gained a row in this long, while the bot claims to
#: be running, means the pipeline is stalled even though every process is up.
#: The Steam key was revoked on 07-05; nothing noticed until 07-09 because
#: liveness was the only thing being checked.
DATA_STALE_AFTER_SEC = 30 * 60.0


@dataclass(frozen=True)
class RuntimeProcess:
    name: str
    pid_file: str
    log_file: str
    args: tuple[str, ...]


def runtime_processes(logs_root: Path) -> tuple[RuntimeProcess, ...]:
    logs = str(logs_root)
    processes = (
        RuntimeProcess(
            name="live-log",
            pid_file="live_logger.pid",
            log_file="live_logger.out",
            args=(
                sys.executable,
                "-m",
                "dota2bot",
                "live-log",
                "--discover-dota",
                "--logs-root",
                logs,
                "--flush-interval-sec",
                "60",
            ),
        ),
        RuntimeProcess(
            name="settle-live",
            pid_file="settle_live.pid",
            log_file="settle_live.out",
            args=(
                sys.executable,
                "-m",
                "dota2bot",
                "settle-live",
                "--logs-root",
                logs,
                "--loop",
                "--interval-sec",
                "120",
            ),
        ),
        RuntimeProcess(
            name="microstructure-log",
            pid_file="microstructure_logger.pid",
            log_file="microstructure_logger.out",
            args=(
                sys.executable,
                "-m",
                "dota2bot",
                "microstructure-log",
                "--discover-dota",
                "--logs-root",
                logs,
                "--rest-reconcile-sec",
                "60",
                "--subscription-refresh-sec",
                "300",
            ),
        ),
        RuntimeProcess(
            name="paper-log",
            pid_file="paper_log.pid",
            log_file="paper_log.out",
            args=(
                sys.executable,
                "-m",
                "dota2bot",
                "paper-log",
                "--logs-root",
                logs,
                "--output-name",
                ACTIVE_PAPER_DECISIONS_NAME,
                "--loop",
                "--interval-sec",
                "300",
            ),
        ),
        RuntimeProcess(
            name="settle-decisions",
            pid_file="settle_decisions.pid",
            log_file="settle_decisions.out",
            args=(
                sys.executable,
                "-m",
                "dota2bot",
                "settle-decisions",
                "--logs-root",
                logs,
                "--decisions-name",
                ACTIVE_PAPER_DECISIONS_NAME,
                "--output-name",
                ACTIVE_SETTLED_PAPER_DECISIONS_NAME,
                "--loop",
                "--interval-sec",
                "300",
            ),
        ),
        RuntimeProcess(
            name="paper-position-log",
            pid_file="paper_position_log.pid",
            log_file="paper_position_log.out",
            args=(
                sys.executable,
                "-m",
                "dota2bot",
                "paper-position-log",
                "--logs-root",
                logs,
                "--input-name",
                ACTIVE_SETTLED_PAPER_DECISIONS_NAME,
                "--output-name",
                "paper_positions",
                "--mode",
                "append",
                "--loop",
                "--interval-sec",
                "300",
            ),
        ),
        RuntimeProcess(
            name="paper-exit-log",
            pid_file="paper_exit_log.pid",
            log_file="paper_exit_log.out",
            args=(
                sys.executable,
                "-m",
                "dota2bot",
                "paper-exit-log",
                "--logs-root",
                logs,
                "--input-name",
                "paper_positions",
                "--output-name",
                DEFAULT_EXIT_OUTPUT_NAME,
                "--loop",
                "--interval-sec",
                "300",
            ),
        ),
        RuntimeProcess(
            name="gc-daemon",
            pid_file="gc_daemon.pid",
            log_file="gc_daemon.out",
            args=(
                sys.executable,
                str(Path(__file__).with_name("gc_daemon.py").resolve()),
            ),
        ),
    )
    if SYSTEM_EXECUTION_MODE == EXECUTION_MODE_RESEARCH_ONLY:
        collection_names = {
            "live-log",
            "settle-live",
            "microstructure-log",
            "gc-daemon",
        }
        return tuple(process for process in processes if process.name in collection_names)
    return processes


def _newest_part(directory: Path) -> Path | None:
    with table_lock(directory, exclusive=False):
        if not directory.is_dir():
            return None
        parts = list(directory.glob("*.parquet"))
        return max(parts, key=lambda p: p.stat().st_mtime) if parts else None


def _latest_health_row(logs_root: Path) -> dict[str, Any] | None:
    """Newest row of live_health, read from the newest part file only.

    live_health is hundreds of megabytes; globbing the whole directory to find
    one row would make `runtime status` unusable.
    """
    directory = logs_root / "live_health"
    with table_lock(directory, exclusive=False):
        if not directory.is_dir():
            return None
        parts = list(directory.glob("*.parquet"))
        if not parts:
            return None
        part = max(parts, key=lambda path: path.stat().st_mtime)
        try:
            import duckdb

            row = duckdb.connect().execute(
                "SELECT * FROM read_parquet(?) ORDER BY received_at_ns DESC LIMIT 1",
                [str(part)],
            ).fetchdf()
        except Exception:  # noqa: BLE001 - a broken health log is itself a stall signal
            return None
    return None if row.empty else row.iloc[0].to_dict()


def data_health(logs_root: Path, *, stale_after_sec: float = DATA_STALE_AFTER_SEC) -> dict[str, Any]:
    """Is the pipeline actually moving data, regardless of process liveness?

    A running process that writes nothing is the failure mode that hid the
    outage for four days, so it must not read as healthy. Liveness is checked
    from live_health's contents rather than file mtimes, because parquet writes
    are buffered and mtimes are lumpy.
    """
    now = time.time()
    part = _newest_part(logs_root / "live_health")
    cycle_age = None if part is None else round(now - part.stat().st_mtime, 1)
    logger_cycling = cycle_age is not None and cycle_age <= stale_after_sec

    row = _latest_health_row(logs_root)
    fetched_games = _num(row.get("fetched_games")) if row else None
    market_rows = _num(row.get("market_side_rows")) if row else None
    source_ok = row.get("game_source_ok") if row else None
    source_error = row.get("source_error") if row else None

    reasons: list[str] = []
    if not logger_cycling:
        age_txt = "never" if cycle_age is None else f"{cycle_age / 60:.0f}m ago"
        reasons.append(f"live_health last written {age_txt}: the live logger is not cycling")
    if source_ok is False and source_error:
        reasons.append(f"game source reported an error: {source_error}")

    return {
        "healthy": not reasons,
        "logger_cycling": logger_cycling,
        "blind_to_game_state": False,
        "live_health_age_sec": cycle_age,
        "fetched_games": fetched_games,
        "market_side_rows": market_rows,
        "source_error": source_error,
        "stale_after_sec": stale_after_sec,
        "reasons": reasons,
    }


def _num(value: Any) -> float | None:
    try:
        if value is None:
            return None
        result = float(value)
    except (TypeError, ValueError):
        return None
    return None if result != result else result  # drop NaN


def run_runtime_command(*, action: str, logs_root: Path = Path("logs"), wait_sec: float = 2.0) -> dict[str, Any]:
    logs_root.mkdir(parents=True, exist_ok=True)
    processes = runtime_processes(logs_root)
    if action == "status":
        statuses = [_status(process, logs_root) for process in processes]
        health = data_health(logs_root)
        any_running = any(row.get("running") for row in statuses)
        if health["logger_cycling"]:
            # The logger is alive and writing: judge it on whether it can see
            # the games, not on whether a pid file happens to be current.
            healthy = health["healthy"]
        else:
            # Nothing is cycling. That is a failure only if we believe the bot
            # is supposed to be up; a fully stopped bot is off, not unhealthy.
            healthy = not any_running
        return {
            "action": action,
            "processes": statuses,
            "data_health": health,
            "healthy": healthy,
        }
    if action == "start":
        artifact = None
        if SYSTEM_EXECUTION_MODE != EXECUTION_MODE_RESEARCH_ONLY:
            artifact = validate_paper_model_artifact(artifact_dir=DEFAULT_MODEL_ARTIFACT_DIR)
        return {
            "action": action,
            "system_execution_mode": SYSTEM_EXECUTION_MODE,
            "artifact": artifact,
            "processes": [_start(process, logs_root) for process in processes],
        }
    if action == "stop":
        return {"action": action, "processes": [_stop(process, logs_root, wait_sec=wait_sec) for process in processes]}
    if action == "restart":
        artifact = None
        if SYSTEM_EXECUTION_MODE != EXECUTION_MODE_RESEARCH_ONLY:
            artifact = validate_paper_model_artifact(artifact_dir=DEFAULT_MODEL_ARTIFACT_DIR)
        stopped = [_stop(process, logs_root, wait_sec=wait_sec) for process in processes]
        started = [_start(process, logs_root) for process in processes]
        return {
            "action": action,
            "system_execution_mode": SYSTEM_EXECUTION_MODE,
            "artifact": artifact,
            "stopped": stopped,
            "processes": started,
        }
    raise ValueError(f"unknown runtime action: {action}")


def add_runtime_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("action", choices=["start", "stop", "restart", "status"])
    parser.add_argument("--logs-root", default="logs")
    parser.add_argument("--wait-sec", type=float, default=2.0)


def format_runtime_result(result: dict[str, Any], *, output_format: str = "json") -> str:
    if output_format == "json":
        return json.dumps(result, indent=2, sort_keys=True)
    rows = result.get("processes", [])
    lines = [f"runtime {result.get('action')}"]
    for row in rows:
        state = "running" if row.get("running") else "stopped"
        owner = " (systemd)" if row.get("external_pids") else ""
        lines.append(f"{row.get('name')}: {state}{owner} pid={row.get('pid')}")
        if row.get("error"):
            lines.append(f"  ! {row['error']}")
    health = result.get("data_health")
    if health:
        lines.append("")
        lines.append("data health: " + ("OK" if health["healthy"] else "STALLED"))
        age = health.get("live_health_age_sec")
        age_txt = "never" if age is None else f"{age / 60:.1f}m ago"
        lines.append(f"  live_health last written: {age_txt}")
        lines.append(
            f"  fetched_games={health.get('fetched_games')} "
            f"market_side_rows={health.get('market_side_rows')}"
        )
        for reason in health["reasons"]:
            lines.append(f"  ! {reason}")
    return "\n".join(lines)


def _start(process: RuntimeProcess, logs_root: Path) -> dict[str, Any]:
    current = _status(process, logs_root)
    if current["external_pids"]:
        # Already running under systemd. Starting a second copy would
        # double-write every log and silently duplicate paper decisions.
        # Checked before `running`, which is also true in this case.
        current["changed"] = False
        current["error"] = (
            f"{process.name} is already running as pid(s) "
            f"{', '.join(str(p) for p in current['external_pids'])} "
            "outside the supervisor (systemd); refusing to start a second copy"
        )
        return current
    if current["running"]:
        current["changed"] = False
        return current
    log_path = logs_root / process.log_file
    with log_path.open("ab") as log_fh:
        child = subprocess.Popen(
            process.args,
            cwd=Path.cwd(),
            stdin=subprocess.DEVNULL,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    _pid_path(process, logs_root).write_text(str(child.pid), encoding="utf-8")
    row = _status(process, logs_root)
    row["changed"] = True
    return row


def _stop(process: RuntimeProcess, logs_root: Path, *, wait_sec: float) -> dict[str, Any]:
    pid = _read_pid(process, logs_root)
    if pid is None or not _is_running(pid, process):
        return {"name": process.name, "pid": pid, "running": False, "changed": False}
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        return {"name": process.name, "pid": pid, "running": False, "changed": False}
    deadline = time.monotonic() + wait_sec
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            return {"name": process.name, "pid": pid, "running": False, "changed": True}
        time.sleep(0.1)
    if _pid_alive(pid):
        os.killpg(pid, signal.SIGKILL)
    return {"name": process.name, "pid": pid, "running": _pid_alive(pid), "changed": True}


def _status(process: RuntimeProcess, logs_root: Path) -> dict[str, Any]:
    pid = _read_pid(process, logs_root)
    owned = bool(pid is not None and _is_running(pid, process))
    external = _external_pids(process, exclude=pid if owned else None)
    return {
        "name": process.name,
        "pid": pid if owned else (external[0] if external else None),
        # systemd owns these loops, so a process we did not start is still a
        # running process. Reporting it as "stopped" is how a pid file that
        # nobody maintains turns into a fake outage.
        "running": owned or bool(external),
        "external_pids": external,
        "pid_file": str(_pid_path(process, logs_root)),
        "log_file": str(logs_root / process.log_file),
        "args": list(process.args),
    }


def _read_pid(process: RuntimeProcess, logs_root: Path) -> int | None:
    path = _pid_path(process, logs_root)
    if not path.exists():
        return None
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except ValueError:
        return None


def _pid_path(process: RuntimeProcess, logs_root: Path) -> Path:
    return logs_root / process.pid_file


def _identity_token(process: RuntimeProcess) -> str:
    """The argv token that distinguishes this loop from its siblings.

    `-m dota2bot live-log ...` -> "live-log"; a bare script -> its basename.
    """
    args = list(process.args)
    if "-m" in args:
        tail = args[args.index("-m") + 2 :]
        for arg in tail:
            if not arg.startswith("-"):
                return arg
    return Path(args[-1]).name


def _proc_cmdline(pid: int) -> list[str] | None:
    """argv of a live pid, or None if unreadable (dead, or no procfs)."""
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except (OSError, ValueError):
        return None
    return [part for part in raw.decode("utf-8", "replace").split("\0") if part]


def _pid_matches(pid: int, process: RuntimeProcess) -> bool:
    cmdline = _proc_cmdline(pid)
    if cmdline is None:
        # No procfs: fall back to bare liveness rather than refusing to run.
        return _pid_alive(pid)
    # The systemd units invoke the GC daemon by absolute path, while the token
    # is its basename, so compare both forms.
    tokens = set(cmdline) | {Path(arg).name for arg in cmdline}
    return _identity_token(process) in tokens


def _external_pids(process: RuntimeProcess, *, exclude: int | None) -> list[int]:
    """Live processes running this loop that the pid file does not account for.

    The loops are owned by systemd user units, so this is the normal case, not
    an error. It matters for two reasons: `status` must report such a loop as
    running rather than stopped, and `start` must not launch a second copy
    beside it.
    """
    proc_root = Path("/proc")
    if not proc_root.is_dir():
        return []
    found: list[int] = []
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid == exclude or pid == os.getpid():
            continue
        if _pid_matches(pid, process):
            found.append(pid)
    return sorted(found)


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _is_running(pid: int, process: RuntimeProcess | None = None) -> bool:
    """Liveness plus identity.

    A bare `os.kill(pid, 0)` says "some process holds this pid", which after a
    reboot or pid wraparound is a different program entirely. A stale pid file
    then reports a dead loop as healthy -- the exact class of blind spot this
    module exists to close.
    """
    if not _pid_alive(pid):
        return False
    if process is None:
        return True
    return _pid_matches(pid, process)
