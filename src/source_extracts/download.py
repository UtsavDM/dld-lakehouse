"""The downloader CLI — one command, run nightly (or whenever).

    dld-download              download everything missing, then re-check
                              recent days for late registrations
    dld-download --dry-run    show what would be downloaded, touch nothing
    dld-download --max-slots 50   stop after 50 days (keeps runs short;
                              the next run resumes automatically)

What one run does, per dataset:

  1. CATCH-UP — ask the watermark bookmark for the last fully downloaded
     day, then download every missing day up to yesterday. First ever run?
     That's the whole year so far (the backfill is just a big catch-up).
     Halted mid-run? The bookmark only advances per completed day, so the
     next run resumes exactly where this one stopped.

  2. LOOKBACK — only once fully caught up: re-download the last few days
     (config: lookback_days), because records can enter the gateway days
     after their transaction date. Re-downloads land as new files; the
     integrated layer keeps the latest version of each record.

Exit codes: 0 = success, 2 = stopped on a throttle signal (never retried).
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import date

from .api_client import DldApiClient, ThrottleSignal
from .config import load_config
from .extract_writer import ExtractWriter, fetch_ts_now
from .slots import lookback_slots, pending_slots
from .watermarks import WatermarkStore

log = logging.getLogger(__name__)


def download_one_day(
    client: DldApiClient,
    writer: ExtractWriter,
    store: WatermarkStore,
    dataset: str,
    dataset_cfg: dict,
    slot: date,
    job: str,
) -> int:
    """Download every page of one day and land it as one immutable file.

    All pages are held in memory until the day completes, so a mid-download
    failure lands nothing: a day is either fully on disk or absent, which
    is what makes the watermark bookmark trustworthy.
    """
    started = time.monotonic()
    pages: list[list[dict]] = []
    n_rows, total = 0, None
    for page in client.fetch_slot(dataset_cfg, slot, slot):
        pages.append(page.rows)
        n_rows += len(page.rows)
        total = page.total
    path = writer.write_slot_fetch(dataset, slot, fetch_ts_now(), pages)
    store.log_run(
        job=job, dataset=dataset, slot=slot.isoformat(), rows=n_rows,
        reported_total=total, pages=len(pages), file=str(path),
        seconds=round(time.monotonic() - started, 1), status="ok",
    )
    log.info("%s %s %s: %d rows (%d pages)", job, dataset, slot, n_rows, len(pages))
    return n_rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--dataset", default="all", help="dataset name or 'all'")
    ap.add_argument("--config", default="config/source_extracts.yaml")
    ap.add_argument(
        "--max-slots", type=int, default=None,
        help="stop after N days this run (the next run resumes)",
    )
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    cfg = load_config(args.config)
    datasets = list(cfg["datasets"]) if args.dataset == "all" else [args.dataset]

    client = DldApiClient(cfg)
    writer = ExtractWriter(cfg["paths"]["extracts_dir"])
    store = WatermarkStore(cfg["paths"]["control_dir"])

    for dataset in datasets:
        pending = pending_slots(store.get(dataset))
        todo = pending[: args.max_slots] if args.max_slots else pending
        caught_up = len(todo) == len(pending)
        relook = lookback_slots(int(cfg["lookback_days"])) if caught_up else []

        if todo:
            log.info(
                "%s: %d days to catch up (%s .. %s)",
                dataset, len(todo), todo[0], todo[-1],
            )
        else:
            log.info("%s: already caught up", dataset)
        if relook:
            log.info("%s: will re-check %d recent days", dataset, len(relook))
        if args.dry_run:
            continue

        try:
            downloaded: set[date] = set()
            for slot in todo:
                download_one_day(
                    client, writer, store, dataset,
                    cfg["datasets"][dataset], slot, job="catch-up",
                )
                store.advance(dataset, slot)
                downloaded.add(slot)
                client.pause()
            for slot in relook:
                if slot in downloaded:
                    continue  # already downloaded moments ago
                download_one_day(
                    client, writer, store, dataset,
                    cfg["datasets"][dataset], slot, job="lookback",
                )
                client.pause()
        except ThrottleSignal as exc:
            # Hard stop, no retry. The watermark is intact, so a later run
            # resumes exactly where this one stopped.
            log.error("politeness stop: %s", exc)
            store.log_run(job="download", dataset=dataset, status="throttled",
                          error=str(exc))
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
