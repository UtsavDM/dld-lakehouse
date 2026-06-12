# ADR 0003: Append-only, immutable extract files; de-duplication downstream

**Status:** accepted (2026-06-12)

## Context
The gateway forgets everything before Jan 1, so the extract files are the
permanent system of record — not a disposable staging area. Late
registrations mean the same day is downloaded more than once (lookback).

## Decision
Extract files are never overwritten. Every download of a day lands a new
file: `source_extracts/{dataset}/slot_date=YYYY-MM-DD/fetch_ts=<utc>.jsonl.gz`,
written to a `.tmp` name and atomically renamed. Each line carries a small
envelope (`dataset`, `slot_date`, `fetch_ts`, `page`) with the source row
verbatim under `record`. The integrated layer de-duplicates via MERGE on
the natural key, latest `fetch_ts` wins.

## Consequences
- Any layer above can be rebuilt from the files at any time — a parsing bug
  never costs data that can no longer be re-downloaded.
- Duplicate downloads are a feature, not waste: the deltas between fetches
  of the same day measure how late records arrive (the future
  "settlement-lag" metric).
- Immutable files are exactly what Spark's streaming file source requires,
  so the deferred streaming phase (ADR 0002) needs no redesign.
- Storage overhead is negligible (gzipped JSONL, ~1.5M rows/year).
