"""Single source of truth for active paper strategy definitions."""

from __future__ import annotations

from dataclasses import dataclass


ACTIVE_MARKET_ANCHOR_MODEL_VERSION = "winprob_evfilter_paper_v1_mapequiv_ask20_50_e05_gt900_mom100nonneg"
ACTIVE_MARKET_ANCHOR_ELIGIBILITY_MODE = "live_executable"
ACTIVE_MARKET_EQUIVALENT_SCOPES = ("map_winner_explicit", "series_decider_equivalent")
ACTIVE_PAPER_DECISIONS_NAME = "paper_validation_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg"
ACTIVE_SETTLED_PAPER_DECISIONS_NAME = "paper_validation_settled_decisions_winprob_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg"
EXECUTION_MODE_RESEARCH_ONLY = "RESEARCH_ONLY"
EXECUTION_MODE_FORWARD_VALIDATION = "FORWARD_VALIDATION"
SYSTEM_EXECUTION_MODE = EXECUTION_MODE_RESEARCH_ONLY


@dataclass(frozen=True)
class StrategySpec:
    model_name: str
    strategy_name: str
    candidate_group: str
    entry_threshold: float
    score_kind: str = "win_prob"
    market_scopes: tuple[str, ...] = ()
    min_ask: float | None = None
    max_ask: float | None = None
    min_game_time_sec: int | None = None
    min_side_mom_100: float | None = None
    min_side_kill_mom: float | None = None
    max_source_update_age_sec: float | None = None
    deterministic_rule: bool = False
    tiered_kill_mom: bool = False
    execution_role: str = "shadow"


ACTIVE_MARKET_ANCHOR_SPECS = (
    # DEMOTED to exploratory per PREREGISTRATION.md "Confirmatory Strategies":
    # on 20,116 settled live snapshots, fair_prob's Brier/AUC is statistically
    # indistinguishable from the raw market ask (bootstrap CI on the
    # difference spans zero), and its standardized coefficient on
    # logit_market_price (1.19) dwarfs every game-state feature (all < 0.30).
    # It is not promotable in this window regardless of live PnL.
    # `candidate_group="primary"` below is exposure-manager/portfolio-mechanics
    # plumbing (controls entries-per-map and opposite-side blocking), not a
    # promotion signal -- do not read it as "this is the confirmatory strategy".
    StrategySpec(
        model_name="winprob_logistic_evfilter",
        strategy_name="paper_winprob_logistic_evfilter_mapequiv_ask20_50_e05_gt900_mom100nonneg",
        candidate_group="primary",
        entry_threshold=0.05,
        score_kind="win_prob_2c",
        market_scopes=ACTIVE_MARKET_EQUIVALENT_SCOPES,
        min_ask=0.20,
        max_ask=0.50,
        min_game_time_sec=900,
        min_side_mom_100=0.0,
        execution_role="shadow",
    ),
    StrategySpec(
        model_name="winprob_logistic_evfilter",
        strategy_name="paper_winprob_logistic_evfilter_mapequiv_ask20_50_e05_gt600_mom100nonneg_shadow",
        candidate_group="primary_shadow",
        entry_threshold=0.05,
        score_kind="win_prob_2c",
        market_scopes=ACTIVE_MARKET_EQUIVALENT_SCOPES,
        min_ask=0.20,
        max_ask=0.50,
        min_game_time_sec=600,
        min_side_mom_100=0.0,
        execution_role="shadow",
    ),
)


MOMENTUM_SHADOW_MARKET_ANCHOR_SPECS = (
    # The one candidate from market_residual_gettoplive_report.md's ablation
    # board that is positive in every walk-forward fold (5/5) and on the
    # lockbox holdout, failing promotion only on Wilson-CI width at n=24 --
    # not on consistency or match concentration like every other ablation.
    # Added as a live shadow to accumulate genuine forward samples; no
    # trustworthy way to backfill more historical power was found (see
    # research/ for the sweep and pre-reset-ledger investigation).
    StrategySpec(
        model_name="market_momentum_logistic",
        strategy_name="paper_market_momentum_logistic_mapequiv_ask20_50_e05_gt600_shadow_v1",
        candidate_group="momentum_shadow",
        entry_threshold=0.05,
        score_kind="win_prob_2c",
        market_scopes=ACTIVE_MARKET_EQUIVALENT_SCOPES,
        min_ask=0.20,
        max_ask=0.50,
        min_game_time_sec=600,
        execution_role="shadow",
    ),
)


BENCHMARK_MARKET_ANCHOR_SPECS = (
    StrategySpec(
        model_name="market_gettoplive_logistic",
        strategy_name="paper_market_gettoplive_mapequiv_ask20_50",
        candidate_group="benchmark",
        entry_threshold=0.12,
        score_kind="win_prob",
        market_scopes=ACTIVE_MARKET_EQUIVALENT_SCOPES,
        min_ask=0.20,
        max_ask=0.50,
        execution_role="control",
    ),
)


CONTROL_MARKET_ANCHOR_SPECS = (
    StrategySpec(
        model_name="market_only_logistic",
        strategy_name="paper_market_only",
        candidate_group="control",
        entry_threshold=0.10,
        score_kind="win_prob",
        market_scopes=ACTIVE_MARKET_EQUIVALENT_SCOPES,
        min_ask=0.20,
        max_ask=0.50,
        execution_role="control",
    ),
)


PAPER_RULE_SPECS = (
    StrategySpec(
        model_name="gettoplive_kill_mom_favorite_hold_rule",
        strategy_name="paper_gettoplive_kill_mom_favorite_hold_v1",
        candidate_group="gettoplive_candidate",
        entry_threshold=1.0,
        score_kind="rule_binary",
        market_scopes=ACTIVE_MARKET_EQUIVALENT_SCOPES,
        min_ask=0.50,
        max_ask=0.80,
        min_side_kill_mom=1.0,
        max_source_update_age_sec=5.0,
        deterministic_rule=True,
        execution_role="disabled",
    ),
    StrategySpec(
        model_name="gettoplive_kill_mom_favorite_hold_rule",
        strategy_name="paper_gettoplive_kill_mom_favorite_hold_v2",
        candidate_group="gettoplive_candidate",
        entry_threshold=1.0,
        score_kind="rule_binary",
        market_scopes=ACTIVE_MARKET_EQUIVALENT_SCOPES,
        min_ask=0.50,
        max_ask=0.80,
        min_side_kill_mom=1.0,
        min_side_mom_100=0.0,
        max_source_update_age_sec=5.0,
        deterministic_rule=True,
        execution_role="disabled",
    ),
    StrategySpec(
        model_name="gettoplive_kill_mom_favorite_hold_rule",
        strategy_name="paper_gettoplive_kill_mom_favorite_ask65_gt600_shadow_v1",
        candidate_group="gettoplive_candidate",
        entry_threshold=1.0,
        score_kind="rule_binary",
        market_scopes=ACTIVE_MARKET_EQUIVALENT_SCOPES,
        min_ask=0.50,
        max_ask=0.65,
        min_side_kill_mom=1.0,
        min_game_time_sec=600,
        max_source_update_age_sec=10.0,
        deterministic_rule=True,
        execution_role="disabled",
    ),
    StrategySpec(
        model_name="gettoplive_kill_mom_benchmark_confirm_rule",
        strategy_name="paper_gettoplive_kill_mom_benchmark_confirm_shadow_v1",
        candidate_group="gettoplive_candidate",
        entry_threshold=1.0,
        score_kind="rule_binary",
        market_scopes=ACTIVE_MARKET_EQUIVALENT_SCOPES,
        min_ask=0.50,
        max_ask=0.80,
        min_side_kill_mom=1.0,
        max_source_update_age_sec=5.0,
        deterministic_rule=True,
        execution_role="disabled",
    ),
    StrategySpec(
        model_name="gettoplive_kill_mom_favorite_hold_rule",
        strategy_name="paper_gettoplive_kill_mom_favorite_ask62_gt600_shadow_v1",
        candidate_group="gettoplive_candidate",
        entry_threshold=1.0,
        score_kind="rule_binary",
        market_scopes=ACTIVE_MARKET_EQUIVALENT_SCOPES,
        min_ask=0.50,
        max_ask=0.62,
        min_side_kill_mom=1.0,
        min_game_time_sec=600,
        max_source_update_age_sec=10.0,
        deterministic_rule=True,
        execution_role="disabled",
    ),
    StrategySpec(
        model_name="gettoplive_kill_mom_favorite_hold_rule",
        strategy_name="paper_gettoplive_kill_mom_favorite_tiered_mom_shadow_v1",
        candidate_group="gettoplive_candidate",
        entry_threshold=1.0,
        score_kind="rule_binary",
        market_scopes=ACTIVE_MARKET_EQUIVALENT_SCOPES,
        min_ask=0.50,
        max_ask=0.80,
        max_source_update_age_sec=5.0,
        deterministic_rule=True,
        tiered_kill_mom=True,
        execution_role="disabled",
    ),
)


PAPER_MARKET_ANCHOR_SPECS = (
    *ACTIVE_MARKET_ANCHOR_SPECS,
    *MOMENTUM_SHADOW_MARKET_ANCHOR_SPECS,
    *BENCHMARK_MARKET_ANCHOR_SPECS,
    *CONTROL_MARKET_ANCHOR_SPECS,
)


PAPER_DECISION_SPECS = (
    *PAPER_MARKET_ANCHOR_SPECS,
    *PAPER_RULE_SPECS,
)

EXECUTION_ROLES = ("confirmatory", "shadow", "control", "disabled")
CONFIRMATORY_SPECS = tuple(
    spec for spec in PAPER_DECISION_SPECS if spec.execution_role == "confirmatory"
)
expected_confirmatory_count = 0 if SYSTEM_EXECUTION_MODE == EXECUTION_MODE_RESEARCH_ONLY else 1
if len(CONFIRMATORY_SPECS) != expected_confirmatory_count:
    raise RuntimeError(
        f"{SYSTEM_EXECUTION_MODE} requires {expected_confirmatory_count} confirmatory "
        f"strategies, got {len(CONFIRMATORY_SPECS)}"
    )

if SYSTEM_EXECUTION_MODE == EXECUTION_MODE_RESEARCH_ONLY:
    from .family_registry import failed_strategy_names

    failed = failed_strategy_names()
    kill_momentum = {spec.strategy_name for spec in PAPER_RULE_SPECS}
    if failed != kill_momentum:
        raise RuntimeError(
            "failed-family registry and deterministic kill-momentum specs diverged: "
            f"registry_only={sorted(failed - kill_momentum)}, "
            f"spec_only={sorted(kill_momentum - failed)}"
        )
    not_disabled = sorted(
        spec.strategy_name for spec in PAPER_RULE_SPECS if spec.execution_role != "disabled"
    )
    if not_disabled:
        raise RuntimeError(f"failed strategies must be disabled: {not_disabled}")

ACTIVE_MARKET_ANCHOR_MODEL_NAMES = tuple(spec.model_name for spec in ACTIVE_MARKET_ANCHOR_SPECS)
