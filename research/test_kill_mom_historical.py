"""VOIDED exact historical 100s kill-momentum analysis.

This script is retained for audit only. Do not run it as evidence for or
against the live 100-second kill-momentum rule. Its input dataset was built with
lookahead by aligning Polymarket wall-clock prices to OpenDota `start_time`,
which is not clean game-clock zero.

See HISTORICAL_KILL_MOMENTUM_VERDICT.md.

Original intent:
The single pre-registered analysis pass. See PREREGISTRATION.md.

H1 (primary, one-sided): among snapshots with book_best_ask in [0.50, 0.80],
game_time_sec > 600 and a defined side_kill_mom,
    P(win | side_kill_mom >= 1) > P(win | side_kill_mom < 1)
estimated as a win-rate difference matched within ask deciles, with a
bootstrap clustered on calendar day. Bound reported at 97.5% one-sided.

H2 (secondary, one-sided, directional): among side_kill_mom >= 1 signals, edge
is decreasing in side_nw. Tested as the sign of the win-rate slope across
side_nw tertiles, day-clustered.

No PnL is claimed. `prices-history` exposes one price and no book, so both arms
carry the same unobserved spread and it cancels inside the matched contrast.

Run once. Any further slice is exploratory and must be labelled as such.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

HIST = Path("logs/research_only/historical")
ASK_LO, ASK_HI = 0.50, 0.80
MIN_GAME_TIME = 600
N_BOOT = 4000
RNG = np.random.default_rng(20260709)
VOID_MESSAGE = (
    "VOIDED: exact historical 100s kill-momentum analysis has lookahead. "
    "See HISTORICAL_KILL_MOMENTUM_VERDICT.md."
)


def _first_per_exposure(df: pd.DataFrame) -> pd.DataFrame:
    """Only for the exploratory sensitivity check. H1 is snapshot-level."""
    return df.sort_values("game_time_sec").drop_duplicates(["match_id", "leg"], keep="first")


def _matched_difference(sig: pd.DataFrame, ctl: pd.DataFrame, edges: np.ndarray) -> float:
    """Win-rate difference, averaged over ask deciles weighted by signal count."""
    num = den = 0.0
    for i in range(len(edges) - 1):
        lo, hi = edges[i], edges[i + 1]
        s = sig[(sig.book_best_ask >= lo) & (sig.book_best_ask < hi)]
        c = ctl[(ctl.book_best_ask >= lo) & (ctl.book_best_ask < hi)]
        if len(s) == 0 or len(c) == 0:
            continue
        num += len(s) * (s.settled_win.mean() - c.settled_win.mean())
        den += len(s)
    return num / den if den else np.nan


def main() -> None:
    raise SystemExit(VOID_MESSAGE)
    snaps = pd.read_parquet(HIST / "snapshots.parquet")
    print(f"snapshots {len(snaps)}  matches {snaps.match_id.nunique()}  days {snaps.day.nunique()}")

    elig = snaps[
        snaps.book_best_ask.between(ASK_LO, ASK_HI)
        & (snaps.game_time_sec > MIN_GAME_TIME)
        & snaps.side_kill_mom.notna()
    ].copy()
    elig["settled_win"] = elig.settled_win.astype(bool)
    print(f"eligible snapshots {len(elig)}  matches {elig.match_id.nunique()}  days {elig.day.nunique()}")

    # H1 is defined over *snapshots*, not exposures (PREREGISTRATION.md:147). A
    # single game contributes snapshots to both arms as its kill window opens and
    # closes; that is the estimand as written. Resampling whole calendar days
    # carries whole matches with them, so the day-clustered bootstrap -- not a
    # dedupe -- is what absorbs the within-match correlation.
    sig = elig[elig.side_kill_mom >= 1.0]
    ctl = elig[elig.side_kill_mom < 1.0]
    print(f"\narm sizes: signal {len(sig)} snapshots / {sig.match_id.nunique()} matches "
          f"/ {sig.day.nunique()} days;  control {len(ctl)} snapshots / "
          f"{ctl.match_id.nunique()} matches / {ctl.day.nunique()} days")

    for name, arm in (("signal (kill_mom>=1)", sig), ("control (kill_mom<1)", ctl)):
        print(f"  {name:24s} win={arm.settled_win.mean():.4f}  mean_ask={arm.book_best_ask.mean():.4f}  "
              f"edge={arm.settled_win.mean()-arm.book_best_ask.mean():+.4f}")

    edges = np.quantile(pd.concat([sig, ctl]).book_best_ask, np.linspace(0, 1, 11))
    edges[-1] += 1e-9
    point = _matched_difference(sig, ctl, edges)
    print(f"\nH1 matched win-rate difference = {point:+.4f}")

    days = sorted(set(sig.day) | set(ctl.day))
    sig_by = {d: g for d, g in sig.groupby("day")}
    ctl_by = {d: g for d, g in ctl.groupby("day")}
    draws = []
    for _ in range(N_BOOT):
        pick = RNG.choice(days, size=len(days), replace=True)
        sp = [sig_by[d] for d in pick if d in sig_by]
        cp = [ctl_by[d] for d in pick if d in ctl_by]
        if not sp or not cp:
            continue
        v = _matched_difference(pd.concat(sp, ignore_index=True), pd.concat(cp, ignore_index=True), edges)
        if np.isfinite(v):
            draws.append(v)
    draws = np.array(draws)
    lb975 = np.percentile(draws, 2.5)
    print(f"  day-clustered bootstrap over {len(days)} days, {len(draws)} draws")
    print(f"  97.5% one-sided lower bound = {lb975:+.4f}")
    print(f"  P(difference <= 0)          = {(draws <= 0).mean():.4f}")
    print(f"\n  H1 {'SUPPORTED' if lb975 > 0 else 'NOT SUPPORTED'} at the pre-registered 97.5% one-sided bound.")

    # ---- H2: edge decreasing in side_nw among signals ----
    s2 = sig[sig.side_nw.notna()].copy()
    if len(s2) >= 30:
        s2["tertile"] = pd.qcut(s2.side_nw, 3, labels=[0, 1, 2], duplicates="drop").astype(int)
        print("\nH2: edge by side_nw tertile among kill_mom>=1 signals")
        for t, g in s2.groupby("tertile"):
            lbl = {0: "behind", 1: "even", 2: "ahead"}[t]
            print(f"  {lbl:7s} n={len(g):5d}  win={g.settled_win.mean():.4f}  "
                  f"ask={g.book_best_ask.mean():.4f}  edge={g.settled_win.mean()-g.book_best_ask.mean():+.4f}")

        def slope(frame: pd.DataFrame) -> float:
            e = frame.groupby("tertile").apply(
                lambda g: g.settled_win.mean() - g.book_best_ask.mean(), include_groups=False
            )
            if len(e) < 2:
                return np.nan
            return float(np.polyfit(e.index.values.astype(float), e.values, 1)[0])

        obs = slope(s2)
        by = {d: g for d, g in s2.groupby("day")}
        d2 = sorted(by)
        sl = []
        for _ in range(N_BOOT):
            pick = RNG.choice(d2, size=len(d2), replace=True)
            g = pd.concat([by[d] for d in pick], ignore_index=True)
            v = slope(g)
            if np.isfinite(v):
                sl.append(v)
        sl = np.array(sl)
        print(f"\n  observed slope of edge on tertile = {obs:+.4f} (negative = edge falls as net worth rises)")
        print(f"  97.5% one-sided upper bound = {np.percentile(sl, 97.5):+.4f}")
        print(f"  P(slope >= 0) = {(sl >= 0).mean():.4f}")
        print(f"  H2 {'SUPPORTED' if np.percentile(sl, 97.5) < 0 else 'NOT SUPPORTED'} "
              "(secondary; cannot promote a strategy)")
    else:
        print("\nH2: too few signal snapshots with side_nw to test.")

    # ---- EXPLORATORY (not pre-registered, cannot promote anything) ----
    # H1 at exposure level: one observation per (match, side), taken at its first
    # eligible snapshot, armed by that snapshot's own kill_mom. This is closer to
    # what a trader would actually experience, but it was not pre-specified, so
    # it is reported for context only and cannot rescue or overturn H1.
    first = _first_per_exposure(elig)
    fs, fc = first[first.side_kill_mom >= 1.0], first[first.side_kill_mom < 1.0]
    if len(fs) and len(fc):
        e2 = np.quantile(first.book_best_ask, np.linspace(0, 1, 11))
        e2[-1] += 1e-9
        print("\n[EXPLORATORY, not pre-registered] H1 at exposure level")
        print(f"  signal {len(fs)} exposures win={fs.settled_win.mean():.4f}  "
              f"control {len(fc)} exposures win={fc.settled_win.mean():.4f}")
        print(f"  matched difference = {_matched_difference(fs, fc, e2):+.4f}")


if __name__ == "__main__":
    main()
