# Dataset Certification

Status: complete for the retained historical sources. This certification does
not create maker-grade data and does not alter `RESEARCH_ONLY`.

## Source audit

The audit intentionally fails on the immutable inputs:

| Check | Evidence | Treatment |
|---|---:|---|
| Mixed event-side grain | 9,284 affected clean rows | Exclude ambiguous rows |
| Clean game-clock regression | 106 reversals / 70 matches | Segment clock streams |
| Ambiguous identifiers | market, condition, and token reuse | Exclude every affected contract |
| Pattern duplicate timestamp | 4,546 groups / 9,092 rows | Deterministically coalesce |
| Critical pattern conflicts | 0 groups | No critical-value arbitration needed |
| Historical receipt clock | not reliable at subsecond grain | Rebuild from parsed UTC and prohibit latency use |

`dataset-audit` exits non-zero unless `--no-fail` is supplied. This prevents
the source captures from being silently treated as certified.

## Certified outputs

`certified_research_dataset_v1.zip` contains:

SHA-256:
`0b8edf5ca4941e0f3c639ead4bd4e8cfd71e75b49ba9a788dfac6d0e9743ea2d`.

| File | Rows | Intended use |
|---|---:|---|
| `canonical_pattern_snapshots.parquet` | 38,231 | State/outcome hypothesis discovery |
| `canonical_pattern_rejects.parquet` | 110 | Pattern exclusion evidence |
| `certified_historical_taker_snapshots.parquet` | 1,904 | Conservative top-of-book taker diagnostics |
| `historical_taker_rejects.parquet` | 32,413 | Complete taker exclusion evidence |
| `certified_markets.parquet` | derived | Unambiguous retained contract mapping |
| `certified_outcomes.parquet` | derived | Retained settlement labels |
| `source_audit.json` | — | Machine-readable input findings |
| `manifest.json` | — | Source and member SHA-256 hashes |

The taker subset requires:

- exact `MAP_WINNER` scope;
- complete market, condition, token, time, and settlement identity;
- unambiguous market/condition/token mapping;
- book age from 0 to 5 seconds;
- strictly two-sided, non-crossed prices;
- spread at most 10 cents;
- at least 100 shares at the ask;
- nonnegative game time;
- source update age from 0 to 30 seconds;
- no mixed event-side grain.

Every game-clock reversal starts a new `clock_segment_id`. Downstream feature,
label, and transition code must not cross a segment boundary.

## Live archive split

`live_settled_top_of_book_20260721.zip` preserves all 66,744 live rows, 82
columns, and 68 matches from the former mixed archive. Exact frame equality was
verified before the old archive was removed. Its manifest explicitly prohibits
maker-fill, queue, subsecond-latency, and confirmatory-promotion use.

SHA-256:
`59728655af4fb7f13661644357833fb6f1fa5a0c537d98ef1a30944c3801e54b`.

## Rebuild and verify

```bash
.venv/bin/python -m dota2bot certify-datasets --root .
.venv/bin/python -m dota2bot verify-certified-data \
  --archive certified_research_dataset_v1.zip
```

The ZIP writer uses fixed member ordering, permissions, timestamps, and
compression settings. Rebuilding from the same pinned dependencies and source
archives produces identical bytes.

## Remaining blocker

The retained data has no full-depth books, trades, queue state, cancellation
attribution, connection validity, as-of market metadata, or boot-scoped
monotonic clocks. Therefore maker `analyzable_map_count` remains zero. The next
data task is collection on the persistent Linux host, not further repair of
these historical tables.
