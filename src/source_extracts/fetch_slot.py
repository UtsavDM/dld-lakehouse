"""Fetch one explicit day, bypassing the watermark — for the year boundary.

The normal CLI can never fetch 31 December. `pending_slots` stops at
"yesterday in Dubai", so on the 31st the 31st is excluded as still
accumulating; and on 1 January the year-boundary branch resets to Jan 1 and
skips it entirely. The day falls through the gap by design.

This tool exists for that one case: run it just after Dubai midnight on
1 January and it asks the gateway for 31 December directly. Whether the
gateway still answers is unknown and untested — "the previous year vanishes
on January 1st" is the documented belief, not a verified cut-over time. If it
answers, the day is saved; if not, nothing is lost but half a minute.

    python -m source_extracts.fetch_slot --slot 2026-12-31

It is deliberately NOT wired into the nightly run. Writing a day the gateway
considers incomplete, or re-fetching an old day on every run, would both be
worse than the gap it patches.

What it does NOT change:
  * the output format — one normal fetch_ts=... file in the day's folder, so
    every downstream layer treats it like any other fetch
  * the politeness policy — same client, same delays, same hard stop on a
    throttle signal
  * the watermark — never touched, so the nightly run's own bookkeeping for
    the new year is unaffected

Caveat worth remembering when reading the result: whatever lands here is one
snapshot with no lookback behind it. Rents in particular keep accruing for
weeks after their contract start (p90 +26 days), and after the rollover there
is no way to collect those stragglers. A 31 December figure will understate
reality permanently — see docs/data-dictionary.md.
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date

from .api_client import DldApiClient, ThrottleSignal
from .config import load_config
from .extract_writer import ExtractWriter, fetch_ts_now
from .watermarks import WatermarkStore

log = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--slot", required=True, help="the day to fetch, YYYY-MM-DD")
    ap.add_argument("--dataset", default="all", help="dataset name or 'all'")
    ap.add_argument("--config", default="config/source_extracts.yaml")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    slot = date.fromisoformat(args.slot)
    cfg = load_config(args.config)
    datasets = list(cfg["datasets"]) if args.dataset == "all" else [args.dataset]

    client = DldApiClient(cfg)
    writer = ExtractWriter(cfg["paths"]["extracts_dir"])
    store = WatermarkStore(cfg["paths"]["control_dir"])

    total_rows = 0
    for dataset in datasets:
        if args.dry_run:
            log.info("would fetch %s %s", dataset, slot)
            continue
        try:
            pages, n_rows, reported = [], 0, None
            for page in client.fetch_slot(cfg["datasets"][dataset], slot, slot):
                pages.append(page.rows)
                n_rows += len(page.rows)
                reported = page.total
        except ThrottleSignal as exc:
            log.error("politeness stop: %s", exc)
            store.log_run(
                job="year-end-probe", dataset=dataset, slot=slot.isoformat(),
                status="throttled", error=str(exc),
            )
            return 2

        if n_rows == 0:
            # Either a genuinely empty day (weekends are empty in transactions)
            # or the year has already been dropped. The run log records the
            # attempt either way; no file is written for an empty probe, so a
            # real zero-row day is not overwritten with a misleading one.
            log.warning(
                "%s %s: 0 rows — either an empty day or the gateway has already "
                "dropped the year. Nothing written.", dataset, slot,
            )
            store.log_run(
                job="year-end-probe", dataset=dataset, slot=slot.isoformat(),
                rows=0, reported_total=reported, status="empty",
            )
            continue

        path = writer.write_slot_fetch(dataset, slot, fetch_ts_now(), pages)
        store.log_run(
            job="year-end-probe", dataset=dataset, slot=slot.isoformat(),
            rows=n_rows, reported_total=reported, pages=len(pages),
            file=str(path), status="ok",
        )
        log.info("%s %s: %d rows -> %s", dataset, slot, n_rows, path)
        total_rows += n_rows
        client.pause()

    log.info("done: %d rows saved for %s", total_rows, slot)
    return 0


if __name__ == "__main__":
    sys.exit(main())
