# ADR 0004: Control state in plain JSON, not Delta

**Status:** accepted (2026-06-12)

## Context
The watermark bookmark and run log are needed by the downloader, which runs
on Windows-host Python with no JVM. Putting control state in Delta would
make the lightest part of the system depend on the heaviest runtime.

## Decision
`data/control/watermarks.json` (atomic tmp-write + rename) and
`data/control/runs.jsonl` (append-only). The watermark contract: "every day
up to and including this date has been downloaded at least once"; it never
moves backwards.

## Consequences
- The downloader is debuggable with a text editor and runnable on any
  Python.
- No cross-process locking — acceptable because exactly one downloader runs
  at a time (scheduler-enforced); revisit if that changes.
- The run log graduates into a queryable ops table (pipeline-health page)
  by simply reading the JSONL with Spark in the reporting layer.
