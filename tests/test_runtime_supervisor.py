from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from dota2bot.runtime_supervisor import (
    RuntimeProcess,
    data_health,
    _identity_token,
    _is_running,
    _pid_matches,
    run_runtime_command,
    runtime_processes,
)


def test_runtime_status_reports_stopped_for_missing_pid_files(tmp_path: Path, monkeypatch):
    # Don't let loops actually running on the developer's machine leak in.
    monkeypatch.setattr("dota2bot.runtime_supervisor._external_pids", lambda process, *, exclude=None: [])

    result = run_runtime_command(action="status", logs_root=tmp_path)

    assert result["action"] == "status"
    assert len(result["processes"]) == len(runtime_processes(tmp_path))
    assert not any(row["running"] for row in result["processes"])


def test_runtime_start_is_idempotent_when_pid_is_running(tmp_path: Path, monkeypatch):
    spec = RuntimeProcess("demo", "demo.pid", "demo.out", ("demo",))
    monkeypatch.setattr("dota2bot.runtime_supervisor.runtime_processes", lambda logs_root: (spec,))
    monkeypatch.setattr("dota2bot.runtime_supervisor._is_running", lambda pid, process=None: pid == 12345)
    monkeypatch.setattr("dota2bot.runtime_supervisor._external_pids", lambda process, *, exclude=None: [])
    monkeypatch.setattr(
        "dota2bot.runtime_supervisor.validate_paper_model_artifact",
        lambda **_: {"valid": True},
    )
    (tmp_path / "demo.pid").write_text("12345", encoding="utf-8")

    result = run_runtime_command(action="start", logs_root=tmp_path)

    assert result["artifact"] is None
    assert result["processes"] == [
        {
            "name": "demo",
            "pid": 12345,
            "running": True,
            "external_pids": [],
            "pid_file": str(tmp_path / "demo.pid"),
            "log_file": str(tmp_path / "demo.out"),
            "args": ["demo"],
            "changed": False,
        }
    ]


def test_runtime_start_refuses_to_double_start_a_systemd_owned_loop(tmp_path: Path, monkeypatch):
    """The loops are owned by systemd and have no pid file here. Launching a
    second copy would double-write every ledger, so `start` must refuse."""
    spec = RuntimeProcess("demo", "demo.pid", "demo.out", ("demo",))
    monkeypatch.setattr("dota2bot.runtime_supervisor.runtime_processes", lambda logs_root: (spec,))
    monkeypatch.setattr("dota2bot.runtime_supervisor._is_running", lambda pid, process=None: False)
    monkeypatch.setattr("dota2bot.runtime_supervisor._external_pids", lambda process, *, exclude=None: [4242])
    monkeypatch.setattr(
        "dota2bot.runtime_supervisor.validate_paper_model_artifact",
        lambda **_: {"valid": True},
    )

    result = run_runtime_command(action="start", logs_root=tmp_path)
    row = result["processes"][0]

    assert row["changed"] is False
    assert "4242" in row["error"]
    assert not (tmp_path / "demo.pid").exists(), "refusing to start must not claim the pid file"


def test_status_reports_a_systemd_owned_loop_as_running_not_stopped(tmp_path: Path, monkeypatch):
    """A pid file nobody maintains must not turn a live loop into a fake outage."""
    spec = RuntimeProcess("demo", "demo.pid", "demo.out", ("demo",))
    monkeypatch.setattr("dota2bot.runtime_supervisor.runtime_processes", lambda logs_root: (spec,))
    monkeypatch.setattr("dota2bot.runtime_supervisor._external_pids", lambda process, *, exclude=None: [4242])

    result = run_runtime_command(action="status", logs_root=tmp_path)
    row = result["processes"][0]

    assert row["running"] is True
    assert row["pid"] == 4242
    assert row["external_pids"] == [4242]


def test_pid_matches_accepts_a_script_invoked_by_absolute_path(monkeypatch):
    """The gc-daemon unit runs `python /abs/path/gc_daemon.py`; the identity
    token is the basename."""
    spec = RuntimeProcess("gc-daemon", "g.pid", "g.out", ("python", "/home/x/dota2bot/gc_daemon.py"))
    monkeypatch.setattr(
        "dota2bot.runtime_supervisor._proc_cmdline",
        lambda pid: ["/venv/bin/python", "/home/tstuv/dota2/dota2bot/gc_daemon.py"],
    )

    assert _pid_matches(1234, spec) is True


def test_is_running_rejects_a_recycled_pid_belonging_to_another_program(
    monkeypatch,
):
    """`os.kill(pid, 0)` only proves *some* process holds the pid. After a
    reboot a stale pid file can point at an unrelated program."""
    spec = RuntimeProcess("live-log", "x.pid", "x.out", ("python", "-m", "dota2bot", "live-log"))
    import os

    # Make identity independent of the outer test launcher. Some agent and CI
    # harnesses include the whole test source or command in pytest's argv.
    monkeypatch.setattr(
        "dota2bot.runtime_supervisor._proc_cmdline",
        lambda pid: ["/usr/bin/python", "-m", "pytest", "-q"],
    )
    assert _is_running(os.getpid()) is True
    assert _is_running(os.getpid(), spec) is False


def test_identity_token_distinguishes_module_loops_from_scripts():
    module_loop = RuntimeProcess("live-log", "x.pid", "x.out", ("python", "-m", "dota2bot", "live-log", "--flag"))
    script_loop = RuntimeProcess("gc-daemon", "y.pid", "y.out", ("python", "/abs/path/gc_daemon.py"))

    assert _identity_token(module_loop) == "live-log"
    assert _identity_token(script_loop) == "gc_daemon.py"


def test_runtime_start_does_not_require_validation_artifact_in_research_only(tmp_path: Path, monkeypatch):
    spec = RuntimeProcess("demo", "demo.pid", "demo.out", ("demo",))
    monkeypatch.setattr("dota2bot.runtime_supervisor.runtime_processes", lambda logs_root: (spec,))
    monkeypatch.setattr("dota2bot.runtime_supervisor._is_running", lambda pid, process=None: pid == 12345)
    monkeypatch.setattr("dota2bot.runtime_supervisor._external_pids", lambda process, *, exclude=None: [])
    monkeypatch.setattr(
        "dota2bot.runtime_supervisor.validate_paper_model_artifact",
        lambda **_: (_ for _ in ()).throw(FileNotFoundError("missing artifact")),
    )
    (tmp_path / "demo.pid").write_text("12345", encoding="utf-8")

    result = run_runtime_command(action="start", logs_root=tmp_path)

    assert result["artifact"] is None
    assert result["processes"][0]["running"] is True


def test_zero_live_games_is_a_healthy_idle_cycle(tmp_path: Path):
    health_dir = tmp_path / "live_health"
    health_dir.mkdir()
    pd.DataFrame(
        [
            {
                "received_at_ns": 1,
                "fetched_games": 0,
                "market_side_rows": 20,
                "game_source_ok": True,
                "source_error": None,
            }
        ]
    ).to_parquet(health_dir / "part-idle.parquet", index=False)

    result = data_health(tmp_path)

    assert result["healthy"] is True
    assert result["fetched_games"] == 0
    assert result["blind_to_game_state"] is False
    assert result["reasons"] == []


def test_explicit_game_source_failure_is_unhealthy(tmp_path: Path):
    health_dir = tmp_path / "live_health"
    health_dir.mkdir()
    pd.DataFrame(
        [
            {
                "received_at_ns": 1,
                "fetched_games": 0,
                "market_side_rows": 20,
                "game_source_ok": False,
                "source_error": "timeout",
            }
        ]
    ).to_parquet(health_dir / "part-error.parquet", index=False)

    result = data_health(tmp_path)

    assert result["healthy"] is False
    assert result["reasons"] == ["game source reported an error: timeout"]


def test_gc_runtime_path_is_repository_relative(tmp_path: Path):
    process = next(row for row in runtime_processes(tmp_path) if row.name == "gc-daemon")

    assert process.args[1].endswith("/dota2bot/gc_daemon.py")
    assert "/home/tstuv/" not in process.args[1]
