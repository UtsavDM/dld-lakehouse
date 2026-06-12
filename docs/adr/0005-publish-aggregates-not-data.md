# ADR 0005: Publish code and aggregates, never raw data

**Status:** accepted (2026-06-12)

## Context
DLD's website terms mention personal/non-commercial use while Dubai's
open-data law (Law 26/2015) mandates free re-use; the tension is unresolved.
The historical archive (Dubai Pulse) went offline mid-migration to
data.dubai (verified 2026-06-12), so redistribution questions are live.

## Decision
The public repo ships **code only** (`data/` is gitignored). The dashboard
publishes **aggregate statistics** (counts, medians, indices by area/month)
— derived facts, not the records themselves. Extract files and record-level
tables (source_extracts, raw, integrated) stay on the local machine. The
repo is non-commercial and carries an "unofficial, not affiliated with DLD"
disclaimer.

## Consequences
- Anyone reproducing the archive runs the pipeline themselves — which is
  also the best demonstration of the project.
- Legal surface is minimal while the engineering remains fully public.
- If data.dubai returns with a clear open license for DLD raw data, this
  decision can be relaxed by a follow-up ADR.
