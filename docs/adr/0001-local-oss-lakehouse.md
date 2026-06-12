# ADR 0001: Local OSS lakehouse (PySpark + Delta), not a cloud platform

**Status:** accepted (2026-06-12)

## Context
Zero-budget constraint: one laptop running 24x7, no cloud spend. Annual data
volume is small (~270k sale transactions + ~1.2M rent contracts). The author
is also using this project to learn the Databricks/Delta stack.

## Decision
Run everything on open-source PySpark + delta-spark on the laptop (Spark
inside WSL2; the downloader on plain Windows Python). Use Databricks Free
Edition only as an optional later *mirror* for showcase — it is cloud-hosted
serverless and cannot be the system of record for a pipeline whose
downloader and archive live on this machine.

## Consequences
- AED 0 infrastructure cost; the OSS APIs are the same ones Databricks
  exposes, so the learning transfers.
- Single-node Spark is overkill for this volume — accepted, because the
  point is demonstrating the patterns (layered lakehouse, idempotent loads,
  MERGE, later streaming) on a stack employers use.
- The laptop is a single point of failure; mitigated by the bounded-downtime
  analysis in ADR 0006 (year-boundary note) and by keeping all code on
  GitHub.
