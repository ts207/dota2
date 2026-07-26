from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.install_systemd_units import render_units


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
COLLECTION_UNIT_NAMES = {
    "dota2-compact.service",
    "dota2-compact.timer",
    "dota2-gc-watchdog.service",
    "dota2-gc-watchdog.timer",
    "dota2-gc.service",
    "dota2-live.service",
    "dota2-microstructure.service",
    "dota2-settle.service",
}


def test_systemd_units_render_without_host_specific_paths(tmp_path: Path):
    env_file = tmp_path / "runtime.env"
    env_file.write_text("STEAM_USERNAME=test\nSTEAM_REFRESH_TOKEN=test\n", encoding="utf-8")
    output = tmp_path / "units"

    rendered = render_units(
        project_root=REPOSITORY_ROOT,
        python=Path(sys.executable),
        env_file=env_file,
        output_dir=output,
    )

    assert {path.name for path in rendered} == COLLECTION_UNIT_NAMES
    assert {path.suffix for path in rendered} == {".service", ".timer"}
    for path in rendered:
        text = path.read_text(encoding="utf-8")
        assert "__PROJECT_ROOT__" not in text
        assert "__PYTHON__" not in text
        assert "__ENV_FILE__" not in text
        assert "/home/tstuv/" not in text
        if path.suffix == ".service":
            assert f"WorkingDirectory={REPOSITORY_ROOT}" in text
            assert f'WorkingDirectory="{REPOSITORY_ROOT}"' not in text


def test_systemd_renderer_rejects_whitespace_paths(tmp_path: Path):
    project = tmp_path / "project with spaces"
    project.mkdir()
    env_file = tmp_path / "runtime.env"
    env_file.write_text("", encoding="utf-8")

    with pytest.raises(ValueError, match="cannot contain whitespace"):
        render_units(
            project_root=project,
            python=Path(sys.executable),
            env_file=env_file,
            output_dir=tmp_path / "units",
        )


def test_rendered_units_pass_systemd_parser(tmp_path: Path):
    if not shutil.which("systemd-analyze"):
        pytest.skip("systemd-analyze is not installed")
    env_file = tmp_path / "runtime.env"
    env_file.write_text("STEAM_USERNAME=test\nSTEAM_REFRESH_TOKEN=test\n", encoding="utf-8")
    rendered = render_units(
        project_root=REPOSITORY_ROOT,
        python=Path(sys.executable),
        env_file=env_file,
        output_dir=tmp_path / "units",
    )

    subprocess.run(
        ["systemd-analyze", "verify", *[str(path) for path in rendered]],
        check=True,
        capture_output=True,
        text=True,
    )
