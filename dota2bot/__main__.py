from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .active_strategy_backtest import (
    add_backtest_active_strategy_args,
    format_active_strategy_backtest,
    parse_thresholds,
    run_active_strategy_backtest,
    run_active_strategy_threshold_sweep,
)
from .audit_logs import add_audit_args, run_audit_logs
from .backtest_exits import (
    add_backtest_exit_args,
    format_exit_backtest,
    parse_min_hold_values,
    run_exit_backtest,
)
from .calibration_report import add_paper_calibration_args, run_paper_calibration_report
from .datasets import extract_datasets
from .dataset_certification import (
    add_dataset_audit_args,
    add_dataset_certification_args,
    add_dataset_verification_args,
    audit_embedded_archives,
    build_certified_archive,
    verify_certified_archive,
)
from .decision_reports import (
    add_paper_validation_report_args,
    add_report_decision_args,
    add_settle_decision_args,
    run_paper_validation_report,
    run_report_decisions,
    run_settle_decisions,
    run_settle_decisions_loop,
)
from .entry_quality_report import (
    add_entry_quality_report_args,
    format_entry_quality_report,
    run_entry_quality_report,
)
from .gettoplive_markout_report import (
    add_gettoplive_markout_args,
    format_gettoplive_markout_report,
    parse_horizons,
    run_gettoplive_markout_report,
)
from .live_logger import add_live_args, run_live_logger
from .microstructure_recorder import add_microstructure_args, run_microstructure_logger
from .microstructure_reaction import (
    add_reaction_report_args,
    format_reaction_report,
    parse_horizons_ms,
    run_reaction_report,
)
from .microstructure_quality import (
    add_microstructure_quality_args,
    format_microstructure_quality_report,
    run_microstructure_quality_report,
)
from .maker_fill_simulator import (
    add_maker_fill_args,
    format_maker_fill_report,
    run_maker_fill_report,
)
from .maker_promotion import (
    add_maker_promotion_args,
    format_maker_promotion_report,
    run_maker_promotion_report,
)
from .stable_state_maker import (
    add_stable_state_maker_args,
    run_stable_state_maker_candidates,
)
from .paper_strategy_logger import (
    add_freeze_paper_model_args,
    add_paper_log_args,
    run_paper_log,
    run_paper_log_loop,
    train_and_save_paper_model_bundle,
)
from .paper_exit_logger import (
    add_paper_exit_log_args,
    add_paper_exit_report_args,
    run_paper_exit_log,
    run_paper_exit_log_loop,
    run_paper_exit_report,
)
from .paper_position_logger import add_paper_position_args, run_paper_positions, run_paper_positions_loop
from .exposure_report import add_exposure_report_args, run_exposure_report
from .position_report import add_position_report_args, run_position_report
from .paper_sizing_report import add_sizing_report_args, run_sizing_report
from .statistical_report import add_statistical_report_args, run_statistical_report
from .reversal_research_report import run_reversal_report
from .replay_bot import run_replay
from .runtime_supervisor import add_runtime_args, format_runtime_result, run_runtime_command
from .settle_live import add_settle_args, run_settle_live, run_settle_live_loop


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def main() -> None:
    load_env_file(Path(".env"))

    parser = argparse.ArgumentParser(prog="dota2bot")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("extract", help="extract local dataset zips into datasets/")

    dataset_audit = sub.add_parser(
        "dataset-audit",
        help="fail-closed audit of the embedded historical dataset sources",
    )
    add_dataset_audit_args(dataset_audit)

    dataset_certification = sub.add_parser(
        "certify-datasets",
        help="build canonical pattern and certified historical taker data",
    )
    add_dataset_certification_args(dataset_certification)

    dataset_verification = sub.add_parser(
        "verify-certified-data",
        help="verify a certified dataset archive and its causal invariants",
    )
    add_dataset_verification_args(dataset_verification)

    replay = sub.add_parser("replay", help="replay certified historical taker rows")
    replay.add_argument("--limit", type=int, default=None)
    replay.add_argument("--logs-root", default="logs")

    live = sub.add_parser("live-log", help="log live Polymarket books and optional Steam TopLive state")
    add_live_args(live)

    microstructure = sub.add_parser(
        "microstructure-log",
        help="record full-depth Polymarket WebSocket events for maker research",
    )
    add_microstructure_args(microstructure)

    reaction = sub.add_parser(
        "microstructure-reaction-report",
        help="measure subsecond GC-detection to valid reconstructed-book reactions",
    )
    add_reaction_report_args(reaction)

    quality = sub.add_parser(
        "microstructure-quality-report",
        help="audit reconstructed-book continuity, timing, and metadata coverage",
    )
    add_microstructure_quality_args(quality)

    maker_fill = sub.add_parser(
        "maker-fill-report",
        help="simulate passive queue fills under three conservative scenarios",
    )
    add_maker_fill_args(maker_fill)

    maker_candidates = sub.add_parser(
        "stable-state-maker-candidates",
        help="generate frozen one-sided stable-state maker research orders",
    )
    add_stable_state_maker_args(maker_candidates)

    maker_promotion = sub.add_parser(
        "maker-promotion-report",
        help="apply maker-specific fill, markout, concentration, and inference gates",
    )
    add_maker_promotion_args(maker_promotion)

    audit = sub.add_parser("audit-logs", help="summarize live parquet log quality")
    add_audit_args(audit)

    settle = sub.add_parser("settle-live", help="join final match outcomes into live side snapshots")
    add_settle_args(settle)

    paper = sub.add_parser("paper-log", help="score live side snapshots into a paper decision ledger")
    add_paper_log_args(paper)

    freeze_paper = sub.add_parser("freeze-paper-model", help="train and save the active paper model artifact")
    add_freeze_paper_model_args(freeze_paper)

    paper_calibration = sub.add_parser("paper-calibration", help="report frozen paper model calibration by ask and edge bucket")
    add_paper_calibration_args(paper_calibration)

    runtime = sub.add_parser("runtime", help="start, stop, restart, or check the bot runtime loops")
    add_runtime_args(runtime)
    runtime.add_argument("--format", choices=["json", "text"], default="json")

    settle_decisions = sub.add_parser("settle-decisions", help="join settled side outcomes into paper decisions")
    add_settle_decision_args(settle_decisions)

    report_decisions = sub.add_parser("report-decisions", help="summarize paper decision performance")
    add_report_decision_args(report_decisions)

    paper_validation_report = sub.add_parser("paper-validation-report", help="summarize forward paper validation status")
    add_paper_validation_report_args(paper_validation_report)

    paper_exit_log = sub.add_parser("paper-exit-log", help="score active paper entries against paper exit rules")
    add_paper_exit_log_args(paper_exit_log)

    paper_exit_report = sub.add_parser("paper-exit-report", help="summarize paper exit rule performance")
    add_paper_exit_report_args(paper_exit_report)

    paper_position_log = sub.add_parser("paper-position-log", help="score decisions into positions")
    add_paper_position_args(paper_position_log)

    exposure_report = sub.add_parser("exposure-report", help="summarize exposure under different limits")
    add_exposure_report_args(exposure_report)

    position_report = sub.add_parser("position-report", help="summarize position ledger")
    add_position_report_args(position_report)

    sizing_report = sub.add_parser("paper-sizing-report", help="simulate position sizing overlays")
    add_sizing_report_args(sizing_report)

    statistical_report = sub.add_parser("statistical-report", help="advanced statistical metrics with bootstrapping")
    add_statistical_report_args(statistical_report)

    reversal_report = sub.add_parser("reversal-research-report", help="research-only price reversal analysis")
    reversal_report.add_argument("--logs-root", type=Path, default=Path("logs"))
    reversal_report.add_argument("--format", type=str, default="markdown")

    backtest_active = sub.add_parser("backtest-active-strategy", help="simple historical backtest for the single active strategy")
    add_backtest_active_strategy_args(backtest_active)

    backtest_exits = sub.add_parser("backtest-exits", help="research-only sell-at-bid exit backtest")
    add_backtest_exit_args(backtest_exits)

    entry_quality = sub.add_parser("entry-quality-report", help="research-only active entry quality diagnostics")
    add_entry_quality_report_args(entry_quality)

    markout = sub.add_parser("gettoplive-markout-report", help="research-only GetTopLive state-change future-price markouts")
    add_gettoplive_markout_args(markout)

    args = parser.parse_args()
    if args.command == "extract":
        print(json.dumps(extract_datasets(), indent=2, sort_keys=True))
    elif args.command == "dataset-audit":
        result = audit_embedded_archives(args.root)
        rendered = json.dumps(result, indent=2, sort_keys=True, default=str)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered + "\n", encoding="utf-8")
        print(rendered)
        if not result["source_passed"] and not args.no_fail:
            raise SystemExit(1)
    elif args.command == "certify-datasets":
        print(
            json.dumps(
                build_certified_archive(
                    root=args.root,
                    output_path=args.output,
                    live_output_path=args.live_output,
                ),
                indent=2,
                sort_keys=True,
                default=str,
            )
        )
    elif args.command == "verify-certified-data":
        result = verify_certified_archive(args.archive)
        print(json.dumps(result, indent=2, sort_keys=True))
        if not result["passed"]:
            raise SystemExit(1)
    elif args.command == "replay":
        result = run_replay(limit=args.limit, logs_root=Path(args.logs_root))
        print(json.dumps(result, indent=2, sort_keys=True))
    elif args.command == "live-log":
        import asyncio

        result = asyncio.run(
            run_live_logger(
                markets_path=Path(args.markets),
                logs_root=Path(args.logs_root),
                interval_sec=args.interval_sec,
                flush_interval_sec=args.flush_interval_sec,
                once=args.once,
                book_only=args.book_only,
                max_tokens=args.max_tokens,
                discover_dota=args.discover_dota,
                discover_active=args.discover_active,
            )
        )
        print(json.dumps(result, indent=2, sort_keys=True))
    elif args.command == "microstructure-log":
        import asyncio

        result = asyncio.run(
            run_microstructure_logger(
                logs_root=Path(args.logs_root),
                markets_path=Path(args.markets),
                token_ids=args.token_id,
                discover_dota=args.discover_dota,
                max_tokens=args.max_tokens,
                heartbeat_sec=args.heartbeat_sec,
                pong_timeout_sec=args.pong_timeout_sec,
                rest_reconcile_sec=args.rest_reconcile_sec,
                subscription_refresh_sec=args.subscription_refresh_sec,
                flush_interval_sec=args.flush_interval_sec,
                reconnect_max_sec=args.reconnect_max_sec,
                max_events=args.max_events,
                ws_url=args.ws_url,
            )
        )
        print(json.dumps(result, indent=2, sort_keys=True))
    elif args.command == "microstructure-reaction-report":
        result = run_reaction_report(
            logs_root=Path(args.logs_root),
            horizons_ms=parse_horizons_ms(args.horizons_ms),
            min_networth_jump=args.min_networth_jump,
            max_state_age_ms=args.max_state_age_ms,
        )
        rendered = format_reaction_report(result, args.format)
        if args.output:
            Path(args.output).write_text(rendered, encoding="utf-8")
        print(rendered)
    elif args.command == "microstructure-quality-report":
        result = run_microstructure_quality_report(logs_root=Path(args.logs_root))
        rendered = format_microstructure_quality_report(result, args.format)
        if args.output:
            Path(args.output).write_text(rendered, encoding="utf-8")
        print(rendered)
    elif args.command == "maker-fill-report":
        result = run_maker_fill_report(
            logs_root=Path(args.logs_root),
            orders_path=Path(args.orders),
            optimistic_cancellation_fraction=args.optimistic_cancellation_fraction,
        )
        rendered = format_maker_fill_report(result, args.format)
        if args.output:
            Path(args.output).write_text(rendered, encoding="utf-8")
        print(rendered)
    elif args.command == "stable-state-maker-candidates":
        candidates = run_stable_state_maker_candidates(
            logs_root=Path(args.logs_root),
            scores_path=Path(args.scores),
        )
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        if output.suffix.lower() == ".csv":
            candidates.to_csv(output, index=False)
        elif output.suffix.lower() in {".parquet", ".pq"}:
            candidates.to_parquet(output, index=False, compression="zstd")
        else:
            raise ValueError("candidate output must be CSV or Parquet")
        print(
            json.dumps(
                {
                    "candidate_orders": int(len(candidates)),
                    "output": str(output),
                    "strategy_name": (
                        str(candidates["strategy_name"].iloc[0])
                        if not candidates.empty
                        else "stable_state_discount_maker_v1"
                    ),
                },
                indent=2,
                sort_keys=True,
            )
        )
    elif args.command == "maker-promotion-report":
        result = run_maker_promotion_report(
            fill_results_path=Path(args.fill_results),
        )
        rendered = format_maker_promotion_report(result, args.format)
        if args.output:
            Path(args.output).write_text(rendered, encoding="utf-8")
        print(rendered)
    elif args.command == "audit-logs":
        print(
            run_audit_logs(
                logs_root=Path(args.logs_root),
                market_scope=args.market_scope,
                output_format=args.format,
            )
        )
    elif args.command == "settle-live":
        if args.loop:
            run_settle_live_loop(
                logs_root=Path(args.logs_root),
                output_name=args.output_name,
                outcomes_name=args.outcomes_name,
                concurrency=args.concurrency,
                interval_sec=args.interval_sec,
            )
            return
        print(
            json.dumps(
                run_settle_live(
                    logs_root=Path(args.logs_root),
                    output_name=args.output_name,
                    outcomes_name=args.outcomes_name,
                    concurrency=args.concurrency,
                ),
                indent=2,
                sort_keys=True,
            )
        )
    elif args.command == "paper-log":
        if args.loop:
            run_paper_log_loop(
                logs_root=Path(args.logs_root),
                input_name=args.input_name,
                output_name=args.output_name,
                artifact_dir=Path(args.artifact_dir),
                batch_rows=args.batch_rows,
                signals_only=args.signals_only,
                limit=args.limit,
                min_received_at_ns=args.min_received_at_ns,
                interval_sec=args.interval_sec,
                research_rescore=args.research_rescore,
            )
            return
        print(
            json.dumps(
                run_paper_log(
                    logs_root=Path(args.logs_root),
                    input_name=args.input_name,
                    output_name=args.output_name,
                    artifact_dir=Path(args.artifact_dir),
                    batch_rows=args.batch_rows,
                    signals_only=args.signals_only,
                    limit=args.limit,
                    min_received_at_ns=args.min_received_at_ns,
                    force_full_rescore=args.force_full_rescore,
                    research_rescore=args.research_rescore,
                    enforce_contract=not args.research_rescore,
                ),
                indent=2,
                sort_keys=True,
            )
        )
    elif args.command == "freeze-paper-model":
        print(
            json.dumps(
                train_and_save_paper_model_bundle(
                    executable_path=Path(args.executable_path),
                    artifact_dir=Path(args.artifact_dir),
                ),
                indent=2,
                sort_keys=True,
            )
        )
    elif args.command == "paper-calibration":
        print(
            run_paper_calibration_report(
                executable_path=Path(args.executable_path),
                artifact_dir=Path(args.artifact_dir),
                eligibility_mode=args.eligibility_mode,
                output_format=args.format,
            )
        )
    elif args.command == "runtime":
        result = run_runtime_command(
            action=args.action,
            logs_root=Path(args.logs_root),
            wait_sec=args.wait_sec,
        )
        print(format_runtime_result(result, output_format=args.format))
        # A running-but-stalled bot must be detectable from a shell/cron exit
        # code, not only by reading the report.
        if result.get("healthy") is False:
            raise SystemExit(1)
    elif args.command == "settle-decisions":
        if args.loop:
            run_settle_decisions_loop(
                logs_root=Path(args.logs_root),
                decisions_name=args.decisions_name,
                settled_side_name=args.settled_side_name,
                output_name=args.output_name,
                interval_sec=args.interval_sec,
            )
            return
        print(
            json.dumps(
                run_settle_decisions(
                    logs_root=Path(args.logs_root),
                    decisions_name=args.decisions_name,
                    settled_side_name=args.settled_side_name,
                    output_name=args.output_name,
                ),
                indent=2,
                sort_keys=True,
            )
        )
    elif args.command == "report-decisions":
        print(
            run_report_decisions(
                logs_root=Path(args.logs_root),
                decisions_name=args.decisions_name,
                output_format=args.format,
            )
        )
    elif args.command == "paper-validation-report":
        print(
            run_paper_validation_report(
                logs_root=Path(args.logs_root),
                decisions_name=args.decisions_name,
                output_format=args.format,
                detail_limit=args.detail_limit,
                artifact_dir=Path(args.artifact_dir),
                enforce_contract=True,
            )
        )
    elif args.command == "paper-exit-log":
        if args.loop:
            run_paper_exit_log_loop(
                logs_root=Path(args.logs_root),
                input_name=args.input_name,
                side_name=args.side_name,
                output_name=args.output_name,
                interval_sec=args.interval_sec,
                source=args.source,
                artifact_dir=Path(args.artifact_dir),
            )
            return
        print(
            json.dumps(
                run_paper_exit_log(
                    logs_root=Path(args.logs_root),
                    input_name=args.input_name,
                    side_name=args.side_name,
                    output_name=args.output_name,
                    batch_rows=args.batch_rows,
                    source=args.source,
                    artifact_dir=Path(args.artifact_dir),
                    enforce_contract=True,
                ),
                indent=2,
                sort_keys=True,
            )
        )
    elif args.command == "paper-exit-report":
        print(
            run_paper_exit_report(
                logs_root=Path(args.logs_root),
                exit_name=args.exit_name,
                output_format=args.format,
                source=args.source,
            )
        )
    elif args.command == "paper-position-log":
        if args.loop:
            run_paper_positions_loop(
                logs_root=Path(args.logs_root),
                input_name=args.input_name,
                output_name=args.output_name,
                mode=args.mode,
                interval_sec=args.interval_sec,
            )
            return
        print(
            json.dumps(
                run_paper_positions(
                    logs_root=Path(args.logs_root),
                    input_name=args.input_name,
                    output_name=args.output_name,
                    mode=args.mode,
                ),
                indent=2,
                sort_keys=True,
            )
        )
    elif args.command == "exposure-report":
        run_exposure_report(
            logs_root=Path(args.logs_root),
            input_name=args.input_name,
        )
    elif args.command == "position-report":
        run_position_report(
            logs_root=Path(args.logs_root),
            input_name=args.input_name,
            strategy_name=args.strategy_name,
        )
    elif args.command == "paper-sizing-report":
        run_sizing_report(
            logs_root=Path(args.logs_root),
            input_name=args.input_name,
            source=args.source,
            bankroll=args.bankroll,
            max_shares=args.max_shares,
            max_map_notional=args.max_map_notional,
            max_position_notional=args.max_position_notional,
            output_format=args.format,
            strategy_name=args.strategy_name,
        )
    elif args.command == "statistical-report":
        run_statistical_report(
            logs_root=Path(args.logs_root),
            input_name=args.input_name,
            source=args.source,
            sizing=args.sizing,
            bootstrap_samples=args.bootstrap_samples,
            seed=args.seed,
            output_format=args.format,
            strategy_name=args.strategy_name,
        )
    elif args.command == "reversal-research-report":
        run_reversal_report(
            logs_root=Path(args.logs_root),
            format_type=args.format,
        )
    elif args.command == "backtest-active-strategy":
        thresholds = parse_thresholds(args.thresholds)
        if thresholds is None:
            result = run_active_strategy_backtest(
                executable_path=Path(args.executable_path),
                live_settled_path=Path(args.live_settled_path),
                include_live=not args.no_live,
            )
        else:
            result = run_active_strategy_threshold_sweep(
                thresholds=thresholds,
                executable_path=Path(args.executable_path),
                live_settled_path=Path(args.live_settled_path),
                include_live=not args.no_live,
            )
        print(format_active_strategy_backtest(result, output_format=args.format))
    elif args.command == "backtest-exits":
        result = run_exit_backtest(
            executable_path=Path(args.executable_path),
            live_settled_path=Path(args.live_settled_path),
            include_live=args.include_live,
            min_hold_sec_values=parse_min_hold_values(args.min_hold_sec),
        )
        print(format_exit_backtest(result, output_format=args.format))
    elif args.command == "entry-quality-report":
        result = run_entry_quality_report(
            executable_path=Path(args.executable_path),
            live_settled_path=Path(args.live_settled_path),
            include_live=args.include_live,
            min_trades=args.min_trades,
        )
        print(format_entry_quality_report(result, output_format=args.format))
    elif args.command == "gettoplive-markout-report":
        result = run_gettoplive_markout_report(
            executable_path=Path(args.executable_path),
            live_settled_path=Path(args.live_settled_path),
            include_live=args.include_live,
            horizons_sec=parse_horizons(args.horizons_sec),
            min_game_time_sec=args.min_game_time_sec,
            min_events=args.min_events,
        )
        print(format_gettoplive_markout_report(result, output_format=args.format))


if __name__ == "__main__":
    main()
