"""The downloader's bookmark, plus a log of every run.

Plain JSON files on purpose (ADR 0004): you can read and fix the
downloader's entire state with a text editor, and the download path needs
no Spark/JVM.

The watermark contract per dataset: "every day up to and including this
date has been downloaded at least once". It only advances after a file is
safely on disk, and it never moves backwards — which is exactly what makes
a halted download resume at the right day.
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timezone
from pathlib import Path


class WatermarkStore:
    def __init__(self, control_dir: str | Path):
        self.control_dir = Path(control_dir)
        self.path = self.control_dir / "watermarks.json"
        self.runs_path = self.control_dir / "runs.jsonl"

    def _load(self) -> dict:
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def get(self, dataset: str) -> date | None:
        entry = self._load().get(dataset)
        return date.fromisoformat(entry["last_complete_slot"]) if entry else None

    def advance(self, dataset: str, slot: date) -> None:
        state = self._load()
        current = state.get(dataset, {}).get("last_complete_slot")
        if current is not None and date.fromisoformat(current) >= slot:
            return  # never move backwards
        state[dataset] = {
            "last_complete_slot": slot.isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        self.control_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)  # atomic swap: a crash never corrupts state

    def log_run(self, **fields) -> None:
        """Append one line per download to runs.jsonl — later, the reporting
        layer reads this log to build the pipeline-health page."""
        self.control_dir.mkdir(parents=True, exist_ok=True)
        fields.setdefault(
            "logged_at", datetime.now(timezone.utc).isoformat(timespec="seconds")
        )
        with self.runs_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(fields, default=str) + "\n")
