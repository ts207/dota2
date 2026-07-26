"""Render portable systemd user units from repository templates."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path


PLACEHOLDERS = {
    "__PROJECT_ROOT__": "project_root",
    "__PYTHON__": "python",
    "__ENV_FILE__": "env_file",
}


def render_units(
    *,
    project_root: Path,
    python: Path,
    env_file: Path,
    output_dir: Path,
) -> list[Path]:
    values = {
        "project_root": _validated_path(project_root, "project root", directory=True),
        "python": _validated_path(python, "Python executable", executable=True),
        "env_file": _validated_path(env_file, "environment file"),
    }
    template_dir = values["project_root"] / "deploy" / "systemd"
    if not template_dir.is_dir():
        raise ValueError(f"systemd templates not found: {template_dir}")

    output_dir.mkdir(parents=True, exist_ok=True)
    rendered: list[Path] = []
    for source in sorted(template_dir.iterdir()):
        if source.suffix not in {".service", ".timer"}:
            continue
        text = source.read_text(encoding="utf-8")
        for placeholder, key in PLACEHOLDERS.items():
            text = text.replace(placeholder, str(values[key]))
        unresolved = [placeholder for placeholder in PLACEHOLDERS if placeholder in text]
        if unresolved:
            raise ValueError(f"unresolved placeholders in {source.name}: {unresolved}")
        target = output_dir / source.name
        target.write_text(text, encoding="utf-8")
        rendered.append(target)
    return rendered


def _validated_path(
    path: Path,
    label: str,
    *,
    directory: bool = False,
    executable: bool = False,
) -> Path:
    resolved = path.expanduser().resolve()
    if not resolved.is_absolute():
        raise ValueError(f"{label} must be absolute")
    if any(character.isspace() for character in str(resolved)):
        raise ValueError(f"{label} cannot contain whitespace: {resolved}")
    if directory and not resolved.is_dir():
        raise ValueError(f"{label} is not a directory: {resolved}")
    if not directory and not resolved.is_file():
        raise ValueError(f"{label} is not a file: {resolved}")
    if executable and not shutil.which(str(resolved)):
        raise ValueError(f"{label} is not executable: {resolved}")
    return resolved


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--python", type=Path, required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path.home() / ".config" / "systemd" / "user",
    )
    args = parser.parse_args()
    rendered = render_units(
        project_root=args.project_root,
        python=args.python,
        env_file=args.env_file,
        output_dir=args.output_dir,
    )
    for path in rendered:
        print(path)


if __name__ == "__main__":
    main()
