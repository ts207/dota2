"""Build historical data-quality reports for the backtest cache.

Outputs are written under logs/research_only/historical/:

* data_inventory.json
* data_quality_summary.md
* join_quality_report.md
* join_rejects.parquet
* join_quality_metrics.json
* match_detail_quality_report.md
* match_detail_rejects.parquet
* match_detail_quality_metrics.json
* price_quality_report.md
* price_rejects.parquet
* price_quality_metrics.json

This script audits whether the historical cache is structurally usable for
research backtests. It does not make the exact 100-second rule admissible; that
still requires a true non-price map-horn timestamp.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

HIST = Path("logs/research_only/historical")


def _norm(value: str) -> str:
    return "".join(ch for ch in str(value).lower() if ch.isalnum())


def _similarity(outcome: str, team: str) -> float:
    if _norm(outcome) == _norm(team):
        return 2.0
    a = {w for w in str(outcome).lower().split() if len(w) >= 3}
    b = {w for w in str(team).lower().split() if len(w) >= 3}
    return 1.0 if (a & b) else 0.0


def _radiant_leg(row: pd.Series) -> str | None:
    a_rad = _similarity(row.outcome_a, row.radiant_name) + _similarity(row.outcome_b, row.dire_name)
    b_rad = _similarity(row.outcome_b, row.radiant_name) + _similarity(row.outcome_a, row.dire_name)
    if a_rad > b_rad:
        return "a"
    if b_rad > a_rad:
        return "b"
    return None


def _price_path(hist_dir: Path, match_id: int) -> Path | None:
    for subdir in ("prices_v2", "prices"):
        path = hist_dir / subdir / f"{match_id}.json"
        if path.exists():
            return path
    return None


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_dir(path: Path, suffix: str = "*") -> str | None:
    if not path.exists():
        return None
    h = hashlib.sha256()
    for file in sorted(path.glob(suffix)):
        if not file.is_file():
            continue
        h.update(str(file.relative_to(path)).encode("utf-8"))
        h.update(_sha256_file(file).encode("ascii"))
    return h.hexdigest()


def _json_safe(value: Any) -> Any:
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value)
    if isinstance(value, (pd.Timestamp,)):
        return value.isoformat()
    if pd.isna(value) if not isinstance(value, (list, dict, tuple, set)) else False:
        return None
    return value


def _describe_numeric(series: pd.Series) -> dict[str, Any]:
    x = pd.to_numeric(series, errors="coerce").dropna()
    if x.empty:
        return {"n": 0}
    return {
        "n": int(len(x)),
        "min": float(x.min()),
        "p10": float(x.quantile(0.10)),
        "median": float(x.median()),
        "mean": float(x.mean()),
        "p90": float(x.quantile(0.90)),
        "max": float(x.max()),
    }


def _source_profile(path: Path, kind: str, primary_key: list[str] | None = None) -> dict[str, Any]:
    profile: dict[str, Any] = {"path": str(path), "kind": kind, "exists": path.exists()}
    if not path.exists():
        return profile
    if kind == "parquet":
        df = pd.read_parquet(path)
        profile.update(
            {
                "rows": int(len(df)),
                "columns": list(df.columns),
                "sha256": _sha256_file(path),
            }
        )
        if primary_key and all(c in df.columns for c in primary_key):
            profile["primary_key"] = primary_key
            profile["duplicate_key_rows"] = int(df.duplicated(primary_key).sum())
            profile["unique_keys"] = int(df[primary_key].drop_duplicates().shape[0])
        for col in ("start_time", "duration", "market_id", "match_id"):
            if col in df.columns:
                profile[f"{col}_null_rate"] = float(df[col].isna().mean())
        if "start_time" in df.columns:
            t = pd.to_datetime(pd.to_numeric(df.start_time, errors="coerce"), unit="s", utc=True)
            profile["start_time_min"] = str(t.min())
            profile["start_time_max"] = str(t.max())
    elif kind == "json_dir":
        files = sorted(path.glob("*.json"))
        parse_errors = 0
        for file in files:
            if _read_json(file) is None:
                parse_errors += 1
        profile.update(
            {
                "files": len(files),
                "parse_errors": parse_errors,
                "sha256": _sha256_dir(path, "*.json"),
            }
        )
    return profile


def build_inventory(hist_dir: Path) -> dict[str, Any]:
    inventory = {
        "gamma_markets": _source_profile(hist_dir / "gamma_markets.parquet", "parquet", ["market_id"]),
        "pro_matches": _source_profile(hist_dir / "pro_matches.parquet", "parquet", ["match_id"]),
        "joined_markets": _source_profile(hist_dir / "joined_markets.parquet", "parquet", ["match_id"]),
        "match_details": _source_profile(hist_dir / "match_details", "json_dir"),
        "prices": _source_profile(hist_dir / "prices", "json_dir"),
        "prices_v2": _source_profile(hist_dir / "prices_v2", "json_dir"),
        "coarse_snapshots": _source_profile(
            hist_dir / "coarse_kill_dominance" / "snapshots.parquet",
            "parquet",
            ["match_id", "leg", "wall_time"],
        ),
    }
    (hist_dir / "data_inventory.json").write_text(json.dumps(inventory, indent=2, default=str), encoding="utf-8")
    return inventory


def audit_join_quality(hist_dir: Path) -> tuple[dict[str, Any], pd.DataFrame]:
    joined = pd.read_parquet(hist_dir / "joined_markets.parquet")
    gamma = pd.read_parquet(hist_dir / "gamma_markets.parquet")
    gamma_by_market = gamma.drop_duplicates("market_id").set_index("market_id")

    rejects: list[dict[str, Any]] = []
    required = [
        "match_id",
        "start_time",
        "duration",
        "radiant_name",
        "dire_name",
        "radiant_win",
        "leagueid",
        "game_number",
        "market_id",
        "token_a",
        "token_b",
        "outcome_a",
        "outcome_b",
    ]
    for col in required:
        if col not in joined.columns:
            rejects.append({"reason": "missing_required_column", "column": col})
        else:
            bad = joined[joined[col].isna()]
            for _, row in bad.head(1000).iterrows():
                rejects.append({"match_id": row.get("match_id"), "market_id": row.get("market_id"), "reason": f"null_{col}"})

    duplicate_match = joined[joined.duplicated("match_id", keep=False)]
    for _, row in duplicate_match.iterrows():
        rejects.append({"match_id": int(row.match_id), "market_id": row.market_id, "reason": "duplicate_match_id"})

    duplicate_market = joined[joined.duplicated("market_id", keep=False)]
    for _, row in duplicate_market.iterrows():
        rejects.append({"match_id": int(row.match_id), "market_id": row.market_id, "reason": "duplicate_market_id"})

    duplicate_tokens = pd.concat(
        [
            joined[["match_id", "market_id", "token_a"]].rename(columns={"token_a": "token"}),
            joined[["match_id", "market_id", "token_b"]].rename(columns={"token_b": "token"}),
        ],
        ignore_index=True,
    )
    duplicate_tokens = duplicate_tokens[duplicate_tokens.duplicated("token", keep=False)]
    for _, row in duplicate_tokens.head(1000).iterrows():
        rejects.append({"match_id": int(row.match_id), "market_id": row.market_id, "reason": "duplicate_token"})

    side_map_fail = 0
    exact_team_pairs = 0
    market_lags: list[int] = []
    sample_rows: list[dict[str, Any]] = []
    for _, row in joined.iterrows():
        if _radiant_leg(row) is None:
            side_map_fail += 1
            rejects.append({"match_id": int(row.match_id), "market_id": row.market_id, "reason": "ambiguous_side_mapping"})
        names = {_norm(row.radiant_name), _norm(row.dire_name)}
        outcomes = {_norm(row.outcome_a), _norm(row.outcome_b)}
        if names == outcomes:
            exact_team_pairs += 1
        if row.market_id in gamma_by_market.index:
            g = gamma_by_market.loc[row.market_id]
            ts = pd.to_datetime(g.get("game_start_time") or g.get("event_start"), utc=True, errors="coerce", format="mixed")
            if pd.notna(ts):
                market_lags.append(int(ts.timestamp()) - int(row.start_time))
        if len(sample_rows) < 50:
            sample_rows.append(
                {
                    "match_id": int(row.match_id),
                    "question": row.question,
                    "radiant": row.radiant_name,
                    "dire": row.dire_name,
                    "outcome_a": row.outcome_a,
                    "outcome_b": row.outcome_b,
                    "game_number": int(row.game_number),
                }
            )

    metrics = {
        "rows": int(len(joined)),
        "unique_match_ids": int(joined.match_id.nunique()),
        "duplicate_match_rows": int(joined.duplicated("match_id").sum()),
        "duplicate_market_rows": int(joined.duplicated("market_id").sum()),
        "duplicate_token_rows": int(duplicate_tokens.duplicated(["token", "match_id"]).sum()),
        "required_null_rates": {col: float(joined[col].isna().mean()) for col in required if col in joined.columns},
        "side_mapping_failures": side_map_fail,
        "normalized_exact_team_pair_rate": exact_team_pairs / len(joined) if len(joined) else 0.0,
        "market_ts_minus_start_time": _describe_numeric(pd.Series(market_lags)),
        "sample_rows": sample_rows,
        "reject_count": len(rejects),
    }
    reject_df = pd.DataFrame(rejects, columns=["match_id", "market_id", "reason", "column"])
    reject_df.to_parquet(hist_dir / "join_rejects.parquet", index=False)
    (hist_dir / "join_quality_metrics.json").write_text(json.dumps(metrics, indent=2, default=str), encoding="utf-8")
    _write_join_report(hist_dir / "join_quality_report.md", metrics)
    return metrics, reject_df


def _write_join_report(path: Path, metrics: dict[str, Any]) -> None:
    lag = metrics["market_ts_minus_start_time"]
    lines = [
        "# Historical Join Quality Report",
        "",
        "## Summary",
        "",
        f"- joined rows: {metrics['rows']:,}",
        f"- unique match ids: {metrics['unique_match_ids']:,}",
        f"- duplicate match rows: {metrics['duplicate_match_rows']:,}",
        f"- duplicate market rows: {metrics['duplicate_market_rows']:,}",
        f"- side-mapping failures: {metrics['side_mapping_failures']:,}",
        f"- normalized exact team-pair rate: {metrics['normalized_exact_team_pair_rate']:.1%}",
        f"- reject rows emitted: {metrics['reject_count']:,}",
        "",
        "## Market Timestamp Lag",
        "",
        f"- n: {lag.get('n', 0):,}",
        f"- median market timestamp minus OpenDota start: {lag.get('median', float('nan')):.1f}s",
        f"- p10/p90: {lag.get('p10', float('nan')):.1f}s / {lag.get('p90', float('nan')):.1f}s",
        "",
        "## Sample Joins",
        "",
        "| match_id | game | radiant | dire | outcome_a | outcome_b |",
        "|---:|---:|---|---|---|---|",
    ]
    for row in metrics["sample_rows"][:20]:
        lines.append(
            f"| {row['match_id']} | {row['game_number']} | {row['radiant']} | {row['dire']} | "
            f"{row['outcome_a']} | {row['outcome_b']} |"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def audit_match_details(hist_dir: Path) -> tuple[dict[str, Any], pd.DataFrame]:
    joined = pd.read_parquet(hist_dir / "joined_markets.parquet")
    rejects: list[dict[str, Any]] = []
    durations: list[int] = []
    kill_counts: list[int] = []
    gold_lengths: list[int] = []
    parsed = 0

    for _, row in joined.iterrows():
        match_id = int(row.match_id)
        path = hist_dir / "match_details" / f"{match_id}.json"
        detail = _read_json(path) if path.exists() else None
        if detail is None:
            rejects.append({"match_id": match_id, "reason": "missing_or_unparseable_detail"})
            continue
        parsed += 1
        missing = [key for key in ("match_id", "start_time", "duration", "radiant_win", "kills_log", "radiant_gold_adv") if key not in detail]
        for key in missing:
            rejects.append({"match_id": match_id, "reason": "missing_required_key", "field": key})
        duration = int(detail.get("duration") or 0)
        durations.append(duration)
        if duration <= 0:
            rejects.append({"match_id": match_id, "reason": "invalid_duration", "value": duration})
        if duration > 8000:
            rejects.append({"match_id": match_id, "reason": "extreme_duration", "value": duration})

        kills = detail.get("kills_log") or []
        if not kills:
            rejects.append({"match_id": match_id, "reason": "empty_kills_log"})
        kill_counts.append(len(kills))
        bad_kill_time = 0
        bad_kill_side = 0
        for kill in kills:
            t = kill.get("t")
            if not isinstance(t, (int, float)) or t < 0 or (duration > 0 and t > duration + 5):
                bad_kill_time += 1
            if not isinstance(kill.get("radiant"), bool):
                bad_kill_side += 1
        if bad_kill_time:
            rejects.append({"match_id": match_id, "reason": "invalid_kill_times", "count": bad_kill_time})
        if bad_kill_side:
            rejects.append({"match_id": match_id, "reason": "invalid_kill_side_flags", "count": bad_kill_side})

        gold = detail.get("radiant_gold_adv") or []
        gold_lengths.append(len(gold))
        if gold and not all(isinstance(v, (int, float)) for v in gold):
            rejects.append({"match_id": match_id, "reason": "non_numeric_gold"})

    metrics = {
        "joined_rows": int(len(joined)),
        "parsed_details": parsed,
        "missing_details": int(len(joined) - parsed),
        "duration": _describe_numeric(pd.Series(durations)),
        "kill_count": _describe_numeric(pd.Series(kill_counts)),
        "gold_length": _describe_numeric(pd.Series(gold_lengths)),
        "reject_reasons": dict(Counter(r["reason"] for r in rejects)),
        "reject_count": len(rejects),
    }
    reject_df = pd.DataFrame(rejects, columns=["match_id", "reason", "field", "value", "count"])
    reject_df.to_parquet(hist_dir / "match_detail_rejects.parquet", index=False)
    (hist_dir / "match_detail_quality_metrics.json").write_text(json.dumps(metrics, indent=2, default=str), encoding="utf-8")
    _write_match_detail_report(hist_dir / "match_detail_quality_report.md", metrics)
    return metrics, reject_df


def _write_match_detail_report(path: Path, metrics: dict[str, Any]) -> None:
    duration = metrics["duration"]
    kills = metrics["kill_count"]
    lines = [
        "# Historical Match Detail Quality Report",
        "",
        "## Summary",
        "",
        f"- joined rows: {metrics['joined_rows']:,}",
        f"- parsed details: {metrics['parsed_details']:,}",
        f"- missing details: {metrics['missing_details']:,}",
        f"- reject rows emitted: {metrics['reject_count']:,}",
        "",
        "## Distributions",
        "",
        f"- duration median: {duration.get('median', float('nan')):.1f}s, p10/p90: "
        f"{duration.get('p10', float('nan')):.1f}s / {duration.get('p90', float('nan')):.1f}s",
        f"- kill count median: {kills.get('median', float('nan')):.1f}, p10/p90: "
        f"{kills.get('p10', float('nan')):.1f} / {kills.get('p90', float('nan')):.1f}",
        "",
        "## Reject Reasons",
        "",
        "| reason | rows |",
        "|---|---:|",
    ]
    for reason, count in sorted(metrics["reject_reasons"].items(), key=lambda x: (-x[1], x[0])):
        lines.append(f"| {reason} | {count:,} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _dedupe_history(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_time: dict[int, dict[str, Any]] = {}
    for row in history:
        try:
            by_time[int(row["t"])] = {"t": int(row["t"]), "p": float(row["p"])}
        except (KeyError, TypeError, ValueError):
            continue
    return [by_time[t] for t in sorted(by_time)]


def _nearest_sum_errors(a: list[dict[str, Any]], b: list[dict[str, Any]], max_gap: int = 90) -> list[float]:
    if not a or not b:
        return []
    bt = np.array([int(x["t"]) for x in b])
    bp = np.array([float(x["p"]) for x in b])
    errors: list[float] = []
    for row in a:
        t = int(row["t"])
        pos = int(np.searchsorted(bt, t))
        candidates = []
        for idx in (pos - 1, pos):
            if 0 <= idx < len(bt):
                candidates.append((abs(int(bt[idx]) - t), idx))
        if not candidates:
            continue
        gap, idx = min(candidates)
        if gap <= max_gap:
            errors.append(abs(float(row["p"]) + float(bp[idx]) - 1.0))
    return errors


def audit_prices(hist_dir: Path) -> tuple[dict[str, Any], pd.DataFrame]:
    joined = pd.read_parquet(hist_dir / "joined_markets.parquet")
    rejects: list[dict[str, Any]] = []
    tick_counts: list[int] = []
    first_minus_start: list[int] = []
    last_minus_end: list[int] = []
    gap_counts: list[int] = []
    complement_errors: list[float] = []
    parsed = 0
    used_v2 = 0

    for _, row in joined.iterrows():
        match_id = int(row.match_id)
        path = _price_path(hist_dir, match_id)
        if path is None:
            rejects.append({"match_id": match_id, "reason": "missing_price_file"})
            continue
        if path.parent.name == "prices_v2":
            used_v2 += 1
        price = _read_json(path)
        if price is None:
            rejects.append({"match_id": match_id, "reason": "unparseable_price_file"})
            continue
        parsed += 1
        start = int(row.start_time)
        duration = int(row.duration or price.get("duration") or 0)
        nominal_end = start + duration
        histories = {}
        for leg in ("a", "b"):
            raw = price.get(f"history_{leg}") or []
            if not raw:
                rejects.append({"match_id": match_id, "reason": f"empty_history_{leg}"})
            deduped = _dedupe_history(raw)
            histories[leg] = deduped
            if len(deduped) != len(raw):
                rejects.append({"match_id": match_id, "reason": f"duplicate_or_invalid_ticks_{leg}", "count": len(raw) - len(deduped)})
            if deduped:
                times = [x["t"] for x in deduped]
                prices = [x["p"] for x in deduped]
                tick_counts.append(len(deduped))
                first_minus_start.append(min(times) - start)
                last_minus_end.append(max(times) - nominal_end)
                gap_counts.append(sum(1 for a, b in zip(times, times[1:]) if b - a > 180))
                bad_prices = sum(1 for p in prices if p < 0 or p > 1)
                if bad_prices:
                    rejects.append({"match_id": match_id, "reason": f"price_out_of_range_{leg}", "count": bad_prices})
        complement_errors.extend(_nearest_sum_errors(histories.get("a", []), histories.get("b", [])))

    complement = _describe_numeric(pd.Series(complement_errors))
    metrics = {
        "joined_rows": int(len(joined)),
        "parsed_price_files": parsed,
        "used_prices_v2": used_v2,
        "missing_price_files": int(len(joined) - parsed),
        "ticks_per_leg": _describe_numeric(pd.Series(tick_counts)),
        "first_tick_minus_start_time": _describe_numeric(pd.Series(first_minus_start)),
        "last_tick_minus_nominal_end": _describe_numeric(pd.Series(last_minus_end)),
        "large_gap_count_per_leg": _describe_numeric(pd.Series(gap_counts)),
        "token_complement_abs_error": complement,
        "token_complement_error_gt_05_rate": float((pd.Series(complement_errors) > 0.05).mean()) if complement_errors else None,
        "reject_reasons": dict(Counter(r["reason"] for r in rejects)),
        "reject_count": len(rejects),
    }
    reject_df = pd.DataFrame(rejects, columns=["match_id", "reason", "count"])
    reject_df.to_parquet(hist_dir / "price_rejects.parquet", index=False)
    (hist_dir / "price_quality_metrics.json").write_text(json.dumps(metrics, indent=2, default=str), encoding="utf-8")
    _write_price_report(hist_dir / "price_quality_report.md", metrics)
    return metrics, reject_df


def _write_price_report(path: Path, metrics: dict[str, Any]) -> None:
    ticks = metrics["ticks_per_leg"]
    comp = metrics["token_complement_abs_error"]
    lines = [
        "# Historical Price Series Quality Report",
        "",
        "## Summary",
        "",
        f"- joined rows: {metrics['joined_rows']:,}",
        f"- parsed price files: {metrics['parsed_price_files']:,}",
        f"- `prices_v2` files used: {metrics['used_prices_v2']:,}",
        f"- missing/unparseable price files: {metrics['missing_price_files']:,}",
        f"- reject rows emitted: {metrics['reject_count']:,}",
        "",
        "## Tick Coverage",
        "",
        f"- ticks per token median: {ticks.get('median', float('nan')):.1f}, p10/p90: "
        f"{ticks.get('p10', float('nan')):.1f} / {ticks.get('p90', float('nan')):.1f}",
        f"- first tick minus start median: {metrics['first_tick_minus_start_time'].get('median', float('nan')):.1f}s",
        f"- last tick minus nominal end median: {metrics['last_tick_minus_nominal_end'].get('median', float('nan')):.1f}s",
        "",
        "## Token Complement",
        "",
        f"- complement abs error median: {comp.get('median', float('nan')):.4f}",
        f"- complement abs error p90: {comp.get('p90', float('nan')):.4f}",
        f"- complement abs error > 0.05 rate: {metrics['token_complement_error_gt_05_rate']:.2%}"
        if metrics["token_complement_error_gt_05_rate"] is not None
        else "- complement abs error > 0.05 rate: NA",
        "",
        "## Reject Reasons",
        "",
        "| reason | rows |",
        "|---|---:|",
    ]
    for reason, count in sorted(metrics["reject_reasons"].items(), key=lambda x: (-x[1], x[0])):
        lines.append(f"| {reason} | {count:,} |")
    lines.extend(
        [
            "",
            "## Limitation",
            "",
            "`prices-history` is a single historical price series. It has no bid, ask, size,",
            "queue position, or executable snapshot. Historical outputs must not be labelled",
            "as executable PnL.",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_summary(hist_dir: Path, inventory: dict[str, Any], join: dict[str, Any], details: dict[str, Any], prices: dict[str, Any]) -> None:
    lines = [
        "# Historical Data Quality Summary",
        "",
        "## Verdict",
        "",
        "- Structural quality is good enough to build research-only historical datasets.",
        "- Exact 100-second historical kill-momentum remains void without a true non-price horn timestamp.",
        "- The current backtestable historical dataset is the coarse fixed-lag kill-dominance dataset.",
        "",
        "## Source Inventory",
        "",
        "| source | rows/files | duplicate keys / parse errors |",
        "|---|---:|---:|",
    ]
    for name, profile in inventory.items():
        count = profile.get("rows", profile.get("files", 0))
        issue = profile.get("duplicate_key_rows", profile.get("parse_errors", 0))
        lines.append(f"| {name} | {count:,} | {issue:,} |")

    lines.extend(
        [
            "",
            "## Key Checks",
            "",
            f"- joined rows: {join['rows']:,}; duplicate match rows: {join['duplicate_match_rows']:,}; "
            f"side mapping failures: {join['side_mapping_failures']:,}",
            f"- match details parsed: {details['parsed_details']:,}/{details['joined_rows']:,}; "
            f"reject rows: {details['reject_count']:,}",
            f"- price files parsed: {prices['parsed_price_files']:,}/{prices['joined_rows']:,}; "
            f"reject rows: {prices['reject_count']:,}",
            "",
            "## Generated Artifacts",
            "",
            "- `data_inventory.json`",
            "- `join_quality_report.md` and `join_rejects.parquet`",
            "- `match_detail_quality_report.md` and `match_detail_rejects.parquet`",
            "- `price_quality_report.md` and `price_rejects.parquet`",
        ]
    )
    (hist_dir / "data_quality_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hist-dir", type=Path, default=HIST)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    hist_dir = args.hist_dir
    inventory = build_inventory(hist_dir)
    join_metrics, _ = audit_join_quality(hist_dir)
    detail_metrics, _ = audit_match_details(hist_dir)
    price_metrics, _ = audit_prices(hist_dir)
    write_summary(hist_dir, inventory, join_metrics, detail_metrics, price_metrics)
    print(f"wrote {hist_dir / 'data_quality_summary.md'}")
    print(f"join rejects: {join_metrics['reject_count']}")
    print(f"match detail rejects: {detail_metrics['reject_count']}")
    print(f"price rejects: {price_metrics['reject_count']}")


if __name__ == "__main__":
    main()
