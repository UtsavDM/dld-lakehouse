"""Date arithmetic: which days still need downloading.

A "slot" is one Dubai-local calendar day — the unit of download, of file
naming, and of the watermark bookmark. The gateway only serves the current
calendar year (verified by probing — ADR 0006), so everything here clamps
to Jan 1 of the current year, and resuming across a year boundary warns
loudly: the dropped days are unrecoverable through this API.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)

DUBAI_TZ = ZoneInfo("Asia/Dubai")


def today_in_dubai() -> date:
    return datetime.now(DUBAI_TZ).date()


def pending_slots(watermark: date | None, today: date | None = None) -> list[date]:
    """Days that have never been downloaded: from the watermark (exclusive)
    through yesterday. Today is never included — it is still accumulating
    records and will be picked up tomorrow."""
    today = today or today_in_dubai()
    year_start = date(today.year, 1, 1)
    if watermark is None:
        start = year_start
    elif watermark.year < today.year:
        log.warning(
            "watermark %s is from a previous year; the gateway no longer serves "
            "%d — the gap through Dec 31 is unrecoverable via the API. "
            "Restarting from %s.",
            watermark, watermark.year, year_start,
        )
        start = year_start
    else:
        start = watermark + timedelta(days=1)
    yesterday = today - timedelta(days=1)
    if start > yesterday:
        return []
    return [start + timedelta(days=n) for n in range((yesterday - start).days + 1)]


def lookback_slots(lookback_days: int, today: date | None = None) -> list[date]:
    """The last `lookback_days` complete days, re-downloaded every night to
    catch registrations that entered the gateway late. Today is excluded."""
    today = today or today_in_dubai()
    year_start = date(today.year, 1, 1)
    start = max(today - timedelta(days=lookback_days), year_start)
    yesterday = today - timedelta(days=1)
    if start > yesterday:
        return []
    return [start + timedelta(days=n) for n in range((yesterday - start).days + 1)]
