# ADR 0007: Business-aligned layer names instead of medallion colors

**Status:** accepted (2026-06-12)

## Context
Medallion terminology (bronze/silver/gold) is Databricks marketing
vocabulary for a much older idea: staged refinement. The names say nothing
about what each layer *is for*.

## Decision
This project names layers by their function, consistently across `src/`,
`config/`, `tests/` and `data/`:

| This project        | Medallion equivalent | Holds |
|---------------------|----------------------|-------|
| `source_extracts`   | landing zone         | immutable downloaded files, the system of record |
| `raw`               | bronze               | extract lines verbatim in Delta + lineage columns |
| `integrated`        | silver               | parsed, typed, de-duplicated facts + dimensions |
| `reporting`         | gold                 | consumption-shaped aggregates |

## Consequences
- Anyone reading the repo learns the architecture from folder names alone.
- The medallion mapping is documented here and in module docstrings, so the
  Databricks-vocabulary conversation (e.g. in interviews) stays easy.
- One package per layer also keeps Python imports honest about
  dependencies: reporting imports nothing from source_extracts.
