"""Canonical, content-addressed contract for paper execution."""

from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import asdict
from pathlib import Path
from typing import Any


CONTRACT_SCHEMA_VERSION = "paper_execution_contract_v1"
BINDING_POLICY_VERSION = "market_binding_ambiguity_reject_v2"
EXPOSURE_POLICY_VERSION = "role_aware_exposure_v1"
FEATURE_SCHEMA_VERSION = "side_features_causal_v1"
SETTLEMENT_POLICY_VERSION = "binary_settlement_v1"

IMPLEMENTATION_FILES = (
    "dota2bot/execution_contract.py",
    "dota2bot/execution_costs.py",
    "dota2bot/contract_router.py",
    "dota2bot/exposure_manager.py",
    "dota2bot/family_registry.py",
    "dota2bot/live_logger.py",
    "dota2bot/live_sources.py",
    "dota2bot/maker_contract.py",
    "dota2bot/maker_fill_simulator.py",
    "dota2bot/maker_promotion.py",
    "dota2bot/microstructure_quality.py",
    "dota2bot/microstructure_reaction.py",
    "dota2bot/microstructure_recorder.py",
    "dota2bot/paper_exit_logger.py",
    "dota2bot/paper_position_logger.py",
    "dota2bot/paper_strategy_logger.py",
    "dota2bot/schemas.py",
    "dota2bot/settle_live.py",
    "dota2bot/side_features.py",
    "dota2bot/strategies.py",
    "dota2bot/strategy_contract.py",
    "dota2bot/stable_state_maker.py",
    "dota2bot/transition_features.py",
)


def build_execution_contract(
    *,
    artifact_dir: Path,
    repository_root: Path | None = None,
    exit_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from .exposure_manager import DEFAULT_LIMITS
    from .execution_costs import FEE_MODEL_VERSION
    from .paper_strategy_logger import (
        DEFAULT_ELIGIBILITY_MODE,
        MODEL_BUNDLE_FILENAME,
        MODEL_MANIFEST_FILENAME,
    )
    from .schemas import DECISION_COLUMNS, EXIT_DECISION_COLUMNS, SIDE_SNAPSHOT_COLUMNS
    from .paper_position_logger import POSITION_COLUMNS
    from .strategy_contract import (
        ACTIVE_MARKET_EQUIVALENT_SCOPES,
        PAPER_DECISION_SPECS,
        SYSTEM_EXECUTION_MODE,
    )
    from .family_registry import (
        FAMILY_REGISTRY_RELATIVE_PATH,
        load_family_registry,
        registry_sha256,
    )
    from .maker_contract import build_maker_research_contract
    from .stable_state_maker import StableStateMakerConfig

    root = repository_root or Path(__file__).resolve().parents[1]
    manifest_path = artifact_dir / MODEL_MANIFEST_FILENAME
    bundle_path = artifact_dir / MODEL_BUNDLE_FILENAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    normalized_manifest = {
        key: value
        for key, value in manifest.items()
        if key not in {"contract_hash", "execution_contract"}
    }
    effective_exit = {
        "strategy_name": "late_mom100_neg_bid70",
        "entry_cost": 0.02,
        "exit_cost": 0.01,
        "min_game_time_sec": 1200,
        "min_exit_bid": 0.70,
        "require_mom300_negative": False,
        **(exit_config or {}),
    }
    implementation_hashes = {
        relative: _sha256_file(root / relative)
        for relative in IMPLEMENTATION_FILES
        if (root / relative).is_file()
    }
    maker_contract = build_maker_research_contract(
        repository_root=root,
        strategy_config=asdict(StableStateMakerConfig()),
    )
    limits = {
        name: asdict(limit)
        for name, limit in sorted(DEFAULT_LIMITS.items())
    }
    return {
        "schema_version": CONTRACT_SCHEMA_VERSION,
        "system_execution_mode": SYSTEM_EXECUTION_MODE,
        "validation_epoch_id": manifest.get("validation_epoch_id"),
        "validation_status": manifest.get("validation_status"),
        "source_commit": manifest.get("source_commit"),
        "artifact": {
            "model_bundle_sha256": _sha256_file(bundle_path),
            "manifest": normalized_manifest,
        },
        "strategies": [_json_safe(asdict(spec)) for spec in PAPER_DECISION_SPECS],
        "strategy_families": {
            "path": str(FAMILY_REGISTRY_RELATIVE_PATH),
            "sha256": registry_sha256(repository_root=root),
            "registry": load_family_registry(repository_root=root),
        },
        "maker_research": maker_contract,
        "features": {
            "schema_version": FEATURE_SCHEMA_VERSION,
            "implementation_hashes": implementation_hashes,
        },
        "schemas": {
            "side_snapshot_columns": SIDE_SNAPSHOT_COLUMNS,
            "decision_columns": DECISION_COLUMNS,
            "position_columns": POSITION_COLUMNS,
            "exit_decision_columns": EXIT_DECISION_COLUMNS,
        },
        "binding": {
            "policy_version": BINDING_POLICY_VERSION,
            "market_scopes": list(ACTIVE_MARKET_EQUIVALENT_SCOPES),
        },
        "entry_execution": {
            "eligibility_mode": DEFAULT_ELIGIBILITY_MODE,
            "price": "best_ask",
            "stress_slippage": 0.02,
            "stale_or_non_executable": "reject",
            "fee_model_version": FEE_MODEL_VERSION,
            "fee_parameter_source": "GET /clob-markets/{condition_id}",
            "fee_curve": "shares * fee_rate * (price * (1 - price)) ** fee_exponent",
            "maker_fee": 0.0,
            "tick_size": "market_specific",
            "minimum_order_size": "market_specific",
            "taker_order_delay": "market_specific",
        },
        "exit_execution": effective_exit,
        "exposure": {
            "policy_version": EXPOSURE_POLICY_VERSION,
            "limits": limits,
        },
        "settlement": {
            "policy_version": SETTLEMENT_POLICY_VERSION,
            "win_payout": 1.0,
            "loss_payout": 0.0,
        },
    }


def contract_hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def attach_execution_contract(
    *,
    artifact_dir: Path,
    repository_root: Path | None = None,
) -> dict[str, Any]:
    from .paper_strategy_logger import MODEL_MANIFEST_FILENAME

    manifest_path = artifact_dir / MODEL_MANIFEST_FILENAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.setdefault("source_commit", _source_commit(repository_root))
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    payload = build_execution_contract(
        artifact_dir=artifact_dir,
        repository_root=repository_root,
    )
    digest = contract_hash(payload)
    manifest["contract_hash"] = digest
    manifest["execution_contract"] = {
        "schema_version": CONTRACT_SCHEMA_VERSION,
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "binding_policy_version": BINDING_POLICY_VERSION,
        "exposure_policy_version": EXPOSURE_POLICY_VERSION,
        "settlement_policy_version": SETTLEMENT_POLICY_VERSION,
    }
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    return {
        "contract_hash": digest,
        "validation_epoch_id": manifest.get("validation_epoch_id"),
        "validation_status": manifest.get("validation_status"),
        "schema_version": CONTRACT_SCHEMA_VERSION,
    }


def validate_execution_contract(
    *,
    artifact_dir: Path,
    repository_root: Path | None = None,
    exit_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from .paper_strategy_logger import MODEL_MANIFEST_FILENAME, VALIDATION_STATUS_ACTIVE

    manifest_path = artifact_dir / MODEL_MANIFEST_FILENAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("validation_status") != VALIDATION_STATUS_ACTIVE:
        raise ValueError(
            f"execution contract epoch is not ACTIVE: {manifest.get('validation_status')!r}"
        )
    recorded = manifest.get("contract_hash")
    if not recorded:
        raise ValueError("artifact manifest is missing contract_hash; create a fresh freeze")
    payload = build_execution_contract(
        artifact_dir=artifact_dir,
        repository_root=repository_root,
        exit_config=exit_config,
    )
    expected = contract_hash(payload)
    if recorded != expected:
        raise ValueError(
            "execution contract mismatch: a model, rule, feature, schema, binding, "
            "exposure, settlement, or execution input changed"
        )
    return {
        "valid": True,
        "contract_hash": expected,
        "validation_epoch_id": manifest.get("validation_epoch_id"),
        "validation_status": manifest.get("validation_status"),
        "schema_version": CONTRACT_SCHEMA_VERSION,
    }


def _source_commit(repository_root: Path | None) -> str:
    root = repository_root or Path(__file__).resolve().parents[1]
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_json(value: Any) -> str:
    return json.dumps(
        _json_safe(value),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value
