# DLD Lakehouse

**An independent, always-on archive and analytics lakehouse for Dubai's
real-estate open data.**

## Why this exists

Dubai Land Department publishes every property sale and rent contract
through an open-data API — but the API only serves **the current calendar
year**. Every January 1st, the previous year vanishes from it. And the
official historical archive (Dubai Pulse) went offline mid-migration to the
new data.dubai portal (observed June 2026), leaving no official programmatic
access to history at all.

> The API forgets last year. This pipeline doesn't.

## How it works (MVP1)

Two moving parts — that's the whole system:

1. **A nightly downloader** (plain Python) saves each day's records as an
   immutable file, and keeps a bookmark so it resumes automatically after
   any downtime.
2. **Spark batch jobs** read those files into a layered lakehouse on Delta.

```mermaid
flowchart LR
    DLD[DLD open-data gateway] -->|nightly polite download| SE[source_extracts<br/>immutable daily files]
    SE -->|Spark batch, verbatim| R[(raw)]
    R -->|parse, type, dedup| I[(integrated)]
    I -->|aggregate| REP[(reporting)]
    REP --> DASH[dashboard - aggregates only]
```

| Layer | Medallion equivalent | Holds |
|---|---|---|
| `source_extracts` | landing zone | downloaded files — the system of record |
| `raw` | bronze | extract lines verbatim in Delta + lineage |
| `integrated` | silver | parsed, typed, de-duplicated facts + dims |
| `reporting` | gold | consumption-shaped aggregates |

The same four names are used in `src/`, `config/`, `tests/` and `data/` —
read any one of them and you know the others. Design decisions (including
the reverse-engineered gateway contract and the politeness policy) are
recorded in [`docs/adr/`](docs/adr/).

What the extracted data actually contains — every field, real examples, and the
traps that silently corrupt an aggregate — is in
[`docs/data-dictionary.md`](docs/data-dictionary.md).

## Status / roadmap

- [x] **MVP1a — downloader**: polite API client, immutable extracts,
      watermark bookmark, one CLI, unit tests
- [ ] **MVP1b — raw**: Spark batch load, extracts → Delta (code ready;
      runs in WSL2)
- [ ] **Phase 2 — integrated + data quality**: explicit schemas, drift
      detection, MERGE de-duplication, dimensions
- [ ] **Phase 3 — reporting + dashboard**: aggregates → static site
      (GitHub Pages, aggregates only)
- [ ] **Later**: near-real-time tier (Structured Streaming over the extract
      folder), MCP server, Databricks Free Edition mirror

## Quickstart

The downloader runs on plain Python (Windows or anywhere):

```bash
python -m venv .venv && . .venv/Scripts/activate   # or bin/activate
pip install -e ".[dev]"
pytest                     # unit tests, no network
dld-download --dry-run     # show what would be downloaded
dld-download               # catch up the year so far (politely throttled;
                           # use --max-slots 50 to keep individual runs short)
```

Schedule `dld-download` nightly and the archive maintains itself.

Spark jobs run in WSL2 (Windows-native Spark needs winutils shims):

```bash
pip install -e ".[spark]"
python -m raw.load_raw --dataset transactions
```

## Politeness & data policy

The downloader is built to be a good citizen of a public service: strictly
sequential requests with jittered pauses, exponential backoff, and a hard
stop — never a retry — on any throttling signal. Typical load is a few dozen
small requests once a night.

This repo publishes **code, never data** (`data/` is gitignored); the
dashboard will publish **aggregate statistics only**. Non-commercial,
unofficial, and not affiliated with the Dubai Land Department. The source
feeds contain public transaction records; no personal data is collected.
