"""Writes downloaded records as immutable extract files.

One download of one day = one gzipped JSONL file:

    data/source_extracts/{dataset}/slot_date=2026-01-02/fetch_ts=<utc>.jsonl.gz

Each line wraps the API row, untouched, in a small envelope:

    {"dataset": ..., "slot_date": ..., "fetch_ts": ..., "page": ...,
     "record": { ...the row exactly as the gateway sent it... }}

Files are never overwritten (ADR 0003): re-downloading a day creates a NEW
file with its own fetch_ts, and the integrated layer later keeps the latest
version of each record. Why immutability matters: the gateway forgets
everything before Jan 1, so these files are the system of record — and any
layer above can be rebuilt from them at any time, without re-downloading.
"""
from __future__ import annotations

import gzip
import json
import os
from datetime import date, datetime, timezone
from pathlib import Path


def fetch_ts_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


class ExtractWriter:
    def __init__(self, extracts_dir: str | Path):
        self.extracts_dir = Path(extracts_dir)

    def slot_dir(self, dataset: str, slot: date) -> Path:
        return self.extracts_dir / dataset / f"slot_date={slot.isoformat()}"

    def write_slot_fetch(
        self, dataset: str, slot: date, fetch_ts: str, pages: list[list[dict]]
    ) -> Path:
        """Write all pages of one day's download as a single file.

        An empty day still lands a zero-line file: "0 transactions that day"
        is a fact worth recording, and the file is the proof of download.
        """
        target_dir = self.slot_dir(dataset, slot)
        target_dir.mkdir(parents=True, exist_ok=True)
        final = target_dir / f"fetch_ts={fetch_ts}.jsonl.gz"
        if final.exists():
            raise FileExistsError(f"extract file already exists: {final}")
        # write to a .tmp name first, then atomically rename: a half-written
        # file is never visible to anything reading *.jsonl.gz
        tmp = final.with_suffix(".gz.tmp")
        with gzip.open(tmp, "wt", encoding="utf-8") as fh:
            for page_idx, rows in enumerate(pages):
                for row in rows:
                    fh.write(
                        json.dumps(
                            {
                                "dataset": dataset,
                                "slot_date": slot.isoformat(),
                                "fetch_ts": fetch_ts,
                                "page": page_idx,
                                "record": row,
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
        os.replace(tmp, final)
        return final
