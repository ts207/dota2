"""Run the immutable historical or development-only research assessment."""

from __future__ import annotations

import argparse
from pathlib import Path

from dota2bot.research_promotion import (
    run_development_walk_forward,
    run_historical_assessment,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode",
        choices=["historical", "development-walk-forward"],
    )
    parser.add_argument(
        "--executable-path",
        type=Path,
        default=Path(
            "datasets/clean_executable_backtest_dataset/"
            "clean_backtest_side_snapshots.parquet"
        ),
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("validation/research"),
    )
    parser.add_argument("--no-reuse", action="store_true")
    args = parser.parse_args()
    manifest = args.output_dir / "research_tiers_v1.json"
    if args.mode == "historical":
        result = run_historical_assessment(
            executable_path=args.executable_path,
            manifest_path=manifest,
            result_path=args.output_dir
            / "historical_promotion_assessment_v1.json",
            report_path=args.output_dir
            / "historical_promotion_assessment_v1.md",
            reuse_frozen=not args.no_reuse,
        )
    else:
        result = run_development_walk_forward(
            executable_path=args.executable_path,
            manifest_path=manifest,
            result_path=args.output_dir / "development_walk_forward_v1.json",
            report_path=args.output_dir / "development_walk_forward_v1.md",
            reuse_frozen=not args.no_reuse,
        )
    print(result["status"])


if __name__ == "__main__":
    main()
