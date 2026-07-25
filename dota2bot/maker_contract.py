"""Content-addressed contract for maker research and promotion."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


MAKER_CONTRACT_SCHEMA_VERSION = "maker_research_contract_v1"
MAKER_IMPLEMENTATION_FILES = (
    "dota2bot/book_reconstruction.py",
    "dota2bot/contract_router.py",
    "dota2bot/execution_costs.py",
    "dota2bot/maker_contract.py",
    "dota2bot/maker_fill_simulator.py",
    "dota2bot/maker_promotion.py",
    "dota2bot/microstructure_quality.py",
    "dota2bot/microstructure_reaction.py",
    "dota2bot/microstructure_recorder.py",
    "dota2bot/schemas.py",
    "dota2bot/stable_state_maker.py",
    "validation/maker/stable_state_discount_maker_v1.json",
)


def build_maker_research_contract(
    *,
    repository_root: Path | None = None,
    strategy_config: dict[str, Any],
    fair_model_hash: str = "UNFROZEN_DEVELOPMENT_MODEL",
) -> dict[str, Any]:
    from .book_reconstruction import BOOK_RECONSTRUCTION_VERSION
    from .execution_costs import FEE_MODEL_VERSION
    from .maker_fill_simulator import MAKER_FILL_SIMULATOR_VERSION
    from .microstructure_quality import MICROSTRUCTURE_QUALITY_VERSION
    from .microstructure_reaction import REACTION_ANALYSIS_VERSION
    from .strategy_contract import SYSTEM_EXECUTION_MODE

    if SYSTEM_EXECUTION_MODE != "RESEARCH_ONLY":
        raise ValueError("maker research contract requires RESEARCH_ONLY mode")
    root = repository_root or Path(__file__).resolve().parents[1]
    missing = [
        relative for relative in MAKER_IMPLEMENTATION_FILES if not (root / relative).is_file()
    ]
    if missing:
        raise FileNotFoundError(f"maker contract files missing: {missing}")
    payload = {
        "schema_version": MAKER_CONTRACT_SCHEMA_VERSION,
        "system_execution_mode": SYSTEM_EXECUTION_MODE,
        "live_order_path": "disabled",
        "maker_rebates_in_pnl": False,
        "fair_model_hash": fair_model_hash,
        "strategy_config": strategy_config,
        "versions": {
            "book_reconstruction": BOOK_RECONSTRUCTION_VERSION,
            "fee_model": FEE_MODEL_VERSION,
            "fill_simulator": MAKER_FILL_SIMULATOR_VERSION,
            "quality": MICROSTRUCTURE_QUALITY_VERSION,
            "reaction": REACTION_ANALYSIS_VERSION,
        },
        "implementation_sha256": {
            relative: _sha256(root / relative)
            for relative in MAKER_IMPLEMENTATION_FILES
        },
    }
    return {
        **payload,
        "contract_hash": hashlib.sha256(
            json.dumps(
                payload,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode("utf-8")
        ).hexdigest(),
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
