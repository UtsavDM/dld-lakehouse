# ADR 0002: MVP1 is nightly batch only; streaming deferred

**Status:** accepted (2026-06-12) — supersedes an earlier three-tier design

## Context
An earlier draft ran three latency tiers from day one (hourly polling,
continuous Spark Structured Streaming, nightly batch). That front-loaded
checkpoints, triggers and continuous jobs before the core layers existed,
and made the system hard to hold in one head.

## Decision
MVP1 is two moving parts:

1. **Nightly downloader** (`dld-download`, plain Python): catch up missing
   days through yesterday, then re-download the last `lookback_days` days to
   catch late registrations.
2. **Spark batch jobs**: extract files → raw (verbatim, full overwrite —
   idempotent and stateless, trivially cheap at ~1.5M rows/year) → then
   integrated → reporting as they are built.

Near-real-time ("today so far" tile, Structured Streaming over the extract
folder) returns as a later phase. The extract-file design already supports
it — immutable files are exactly what a streaming file source needs — so
nothing gets rebuilt.

## Consequences
- The whole MVP fits in three sentences: a nightly command downloads each
  day's records as a file; a bookmark makes it resume after downtime; Spark
  reads those files like any other lake.
- Dashboard freshness is daily, not minutes, until the streaming phase.
- Full-overwrite raw loads trade a few seconds of compute for zero state —
  the right trade until volume says otherwise.
