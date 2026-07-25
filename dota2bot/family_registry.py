"""Content-addressed strategy-family eligibility registry."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


FAMILY_REGISTRY_SCHEMA_VERSION = "strategy_family_registry_v1"
FAMILY_REGISTRY_RELATIVE_PATH = Path("validation/strategy_family_registry_v1.json")
FAMILY_STATUSES = {"research", "candidate", "failed", "retired"}


def load_family_registry(*, repository_root: Path | None = None) -> dict[str, Any]:
    root = repository_root or Path(__file__).resolve().parents[1]
    path = root / FAMILY_REGISTRY_RELATIVE_PATH
    registry = json.loads(path.read_text(encoding="utf-8"))
    validate_family_registry(registry, repository_root=root)
    return registry


def validate_family_registry(
    registry: dict[str, Any],
    *,
    repository_root: Path | None = None,
) -> None:
    root = repository_root or Path(__file__).resolve().parents[1]
    if registry.get("schema_version") != FAMILY_REGISTRY_SCHEMA_VERSION:
        raise ValueError("strategy family registry schema_version is unsupported")
    if registry.get("system_mode") != "RESEARCH_ONLY":
        raise ValueError("strategy family registry must fail closed in RESEARCH_ONLY mode")

    families = registry.get("families")
    if not isinstance(families, dict) or not families:
        raise ValueError("strategy family registry must contain at least one family")

    registered_strategies: set[str] = set()
    for family_id, family in families.items():
        if not isinstance(family, dict):
            raise ValueError(f"strategy family {family_id!r} must be an object")
        status = family.get("status")
        if status not in FAMILY_STATUSES:
            raise ValueError(f"strategy family {family_id!r} has invalid status {status!r}")
        if status == "failed":
            if family.get("live_risk_eligible") is not False:
                raise ValueError(f"failed family {family_id!r} cannot be live-risk eligible")
            if family.get("forward_validation_eligible") is not False:
                raise ValueError(f"failed family {family_id!r} cannot be validation eligible")
        strategies = family.get("strategies")
        if not isinstance(strategies, list) or not strategies:
            raise ValueError(f"strategy family {family_id!r} must list its strategies")
        duplicate = registered_strategies.intersection(strategies)
        if duplicate:
            raise ValueError(f"strategies registered in multiple families: {sorted(duplicate)}")
        registered_strategies.update(strategies)
        for evidence in family.get("evidence", []):
            _validate_evidence(evidence, repository_root=root)


def failed_strategy_names(*, repository_root: Path | None = None) -> frozenset[str]:
    registry = load_family_registry(repository_root=repository_root)
    names = {
        strategy
        for family in registry["families"].values()
        if family["status"] == "failed"
        for strategy in family["strategies"]
    }
    return frozenset(names)


def registry_sha256(*, repository_root: Path | None = None) -> str:
    root = repository_root or Path(__file__).resolve().parents[1]
    return _sha256_file(root / FAMILY_REGISTRY_RELATIVE_PATH)


def _validate_evidence(evidence: Any, *, repository_root: Path) -> None:
    if not isinstance(evidence, dict):
        raise ValueError("strategy family evidence entry must be an object")
    relative = evidence.get("path")
    recorded = evidence.get("sha256")
    if not isinstance(relative, str) or not relative:
        raise ValueError("strategy family evidence path is required")
    if not isinstance(recorded, str) or len(recorded) != 64:
        raise ValueError(f"strategy family evidence hash is invalid for {relative!r}")
    path = repository_root / relative
    if not path.is_file():
        raise ValueError(f"strategy family evidence is missing: {relative}")
    actual = _sha256_file(path)
    if actual != recorded:
        raise ValueError(f"strategy family evidence hash mismatch: {relative}")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
