from __future__ import annotations

from pathlib import Path

import pytest

from dota2bot.runtime_supervisor import (
    RuntimeProcess,
    _identity_token,
    _is_running,
    run_runtime_command,
    runtime_processes,
)


def test_runtime_status_reports_stopped_for_missing_pid_files(tmp_path: Path):
    result = run_runtime_command(action="status", logs_root=tmp_path)

    assert result["action"] == "status"
    assert len(result["processes"]) == len(runtime_processes(tmp_path))
    assert not any(row["running"] for row in result["processes"])


def test_runtime_start_is_idempotent_when_pid_is_running(tmp_path: Path, monkeypatch):
    spec = RuntimeProcess("demo", "demo.pid", "demo.out", ("demo",))
    monkeypatch.setattr("dota2bot.runtime_supervisor.runtime_processes", lambda logs_root: (spec,))
    monkeypatch.setattr("dota2bot.runtime_supervisor._is_running", lambda pid, process=None: pid == 12345)
    monkeypatch.setattr("dota2bot.runtime_supervisor._orphan_pids", lambda process, *, exclude=None: [])
    monkeypatch.setattr(
        "dota2bot.runtime_supervisor.validate_paper_model_artifact",
        lambda **_: {"valid": True},
    )
    (tmp_path / "demo.pid").write_text("12345", encoding="utf-8")

    result = run_runtime_command(action="start", logs_root=tmp_path)

    assert result["artifact"] == {"valid": True}
    assert result["processes"] == [
        {
            "name": "demo",
            "pid": 12345,
            "running": True,
            "orphan_pids": [],
            "pid_file": str(tmp_path / "demo.pid"),
            "log_file": str(tmp_path / "demo.out"),
            "args": ["demo"],
            "changed": False,
        }
    ]


def test_runtime_start_refuses_to_double_start_an_untracked_loop(tmp_path: Path, monkeypatch):
    """A loop started outside the supervisor has no pid file. Launching a second
    copy would double-write every ledger, so `start` must refuse."""
    spec = RuntimeProcess("demo", "demo.pid", "demo.out", ("demo",))
    monkeypatch.setattr("dota2bot.runtime_supervisor.runtime_processes", lambda logs_root: (spec,))
    monkeypatch.setattr("dota2bot.runtime_supervisor._is_running", lambda pid, process=None: False)
    monkeypatch.setattr("dota2bot.runtime_supervisor._orphan_pids", lambda process, *, exclude=None: [4242])
    monkeypatch.setattr(
        "dota2bot.runtime_supervisor.validate_paper_model_artifact",
        lambda **_: {"valid": True},
    )

    result = run_runtime_command(action="start", logs_root=tmp_path)
    row = result["processes"][0]

    assert row["changed"] is False
    assert row["running"] is False
    assert "4242" in row["error"]
    assert not (tmp_path / "demo.pid").exists(), "refusing to start must not claim the pid file"


def test_runtime_status_is_unhealthy_when_a_loop_runs_outside_the_supervisor(tmp_path: Path, monkeypatch):
    spec = RuntimeProcess("demo", "demo.pid", "demo.out", ("demo",))
    monkeypatch.setattr("dota2bot.runtime_supervisor.runtime_processes", lambda logs_root: (spec,))
    monkeypatch.setattr("dota2bot.runtime_supervisor._orphan_pids", lambda process, *, exclude=None: [4242])

    result = run_runtime_command(action="status", logs_root=tmp_path)

    assert result["processes"][0]["orphan_pids"] == [4242]
    assert result["healthy"] is False


def test_is_running_rejects_a_recycled_pid_belonging_to_another_program():
    """`os.kill(pid, 0)` only proves *some* process holds the pid. After a
    reboot a stale pid file can point at an unrelated program."""
    spec = RuntimeProcess("live-log", "x.pid", "x.out", ("python", "-m", "dota2bot", "live-log"))
    import os

    # This very pytest process is alive, but it is not `live-log`.
    assert _is_running(os.getpid()) is True
    assert _is_running(os.getpid(), spec) is False


def test_identity_token_distinguishes_module_loops_from_scripts():
    module_loop = RuntimeProcess("live-log", "x.pid", "x.out", ("python", "-m", "dota2bot", "live-log", "--flag"))
    script_loop = RuntimeProcess("gc-daemon", "y.pid", "y.out", ("python", "/abs/path/gc_daemon.py"))

    assert _identity_token(module_loop) == "live-log"
    assert _identity_token(script_loop) == "gc_daemon.py"


def test_runtime_start_fails_before_launch_when_artifact_is_invalid(tmp_path: Path, monkeypatch):
    spec = RuntimeProcess("demo", "demo.pid", "demo.out", ("demo",))
    monkeypatch.setattr("dota2bot.runtime_supervisor.runtime_processes", lambda logs_root: (spec,))
    monkeypatch.setattr(
        "dota2bot.runtime_supervisor.validate_paper_model_artifact",
        lambda **_: (_ for _ in ()).throw(FileNotFoundError("missing artifact")),
    )

    with pytest.raises(FileNotFoundError, match="missing artifact"):
        run_runtime_command(action="start", logs_root=tmp_path)

    assert not (tmp_path / "demo.pid").exists()
