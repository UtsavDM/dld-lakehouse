"""HTTP client for the DLD open-data gateway.

The gateway is keyless but undocumented; the request shape was reverse-
engineered from dubailand.gov.ae's own page scripts and is written up in
ADR 0006. In short:

    POST {base_url}/{transactions|rents}
    headers: consumer-id (public, scraped from DLD's page), AppUser (empty)
    body:    all P_* keys present, dates in MM/DD/YYYY,
             P_TAKE/P_SKIP for pagination

Politeness is enforced HERE, in one place, as hard rules (ADR 0006):
requests are sequential with a jittered pause; server errors back off
exponentially and give up after a few tries; anything that looks like
throttling (HTTP 429, or an HTML/captcha page instead of JSON) aborts the
whole run immediately — a polite client never retries into a throttle.
"""
from __future__ import annotations

import logging
import random
import re
import time
from dataclasses import dataclass
from datetime import date

import requests

log = logging.getLogger(__name__)

DATE_FMT = "%m/%d/%Y"  # the gateway expects US-style dates


class ThrottleSignal(Exception):
    """The gateway signalled throttling (HTTP 429 or a captcha page).
    The run must stop — never retry into a throttle."""


@dataclass
class PageResult:
    """One page of one download: the rows plus the gateway-reported total."""
    page: int
    rows: list[dict]
    total: int | None


def to_api_date(d: date) -> str:
    return d.strftime(DATE_FMT)


class DldApiClient:
    def __init__(self, cfg: dict, session: requests.Session | None = None):
        api = cfg["api"]
        self.base_url = api["base_url"].rstrip("/")
        self.page_size = int(api["page_size"])
        self.timeout = int(api["request_timeout_s"])
        pol = api["politeness"]
        self.min_delay = float(pol["min_delay_s"])
        self.jitter = float(pol["jitter_s"])
        self.max_retries = int(pol["max_retries"])
        self.backoff_base = float(pol["backoff_base_s"])
        self._scrape_url = api["consumer_id_scrape_url"]
        self._consumer_id_fallback = api["consumer_id_fallback"]
        self._consumer_id: str | None = None
        # session is injectable so tests can fake the network entirely
        self.session = session or requests.Session()

    # -- consumer id ---------------------------------------------------------
    def consumer_id(self) -> str:
        """The live value scraped from DLD's page, or the config fallback.
        Scraped once per run and cached — the id is public but can rotate."""
        if self._consumer_id is None:
            self._consumer_id = self._scrape_consumer_id() or self._consumer_id_fallback
        return self._consumer_id

    def _scrape_consumer_id(self) -> str | None:
        try:
            resp = self.session.get(self._scrape_url, timeout=self.timeout)
            m = re.search(r'"consumerId"\s*:\s*"([^"]+)"', resp.text)
            return m.group(1) if m else None
        except requests.RequestException as exc:
            log.warning("consumer-id scrape failed (%s); using fallback", exc)
            return None

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "consumer-id": self.consumer_id(),
            "AppUser": "",
            "User-Agent": "dld-lakehouse/0.1 (open-source archive pipeline)",
        }

    # -- transport -----------------------------------------------------------
    def _post(self, endpoint: str, body: dict) -> dict:
        """One request with retry/backoff for server errors and a hard stop
        for throttle signals."""
        url = f"{self.base_url}/{endpoint}"
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            if attempt:
                pause = self.backoff_base * (2 ** (attempt - 1))
                log.warning(
                    "retry %d/%d for %s in %.0fs",
                    attempt, self.max_retries, endpoint, pause,
                )
                time.sleep(pause)
            try:
                resp = self.session.post(
                    url, json=body, headers=self._headers(), timeout=self.timeout
                )
            except requests.RequestException as exc:
                last_exc = exc
                continue
            if resp.status_code == 429:
                raise ThrottleSignal(f"HTTP 429 from {endpoint}")
            if resp.status_code >= 500:
                last_exc = RuntimeError(f"HTTP {resp.status_code} from {endpoint}")
                continue
            resp.raise_for_status()
            try:
                return resp.json()
            except ValueError as exc:
                # HTML instead of JSON usually means a captcha/WAF page
                raise ThrottleSignal(
                    f"non-JSON response from {endpoint} (possible captcha gate)"
                ) from exc
        raise RuntimeError(f"{endpoint}: exhausted retries") from last_exc

    # -- downloading ---------------------------------------------------------
    def fetch_slot(self, dataset_cfg: dict, slot_from: date, slot_to: date):
        """Download one date window page by page, yielding each PageResult.

        Pagination stops when a page comes back short, or when we have
        reached the TOTAL count the gateway reports in every row.
        """
        endpoint = dataset_cfg["endpoint"]
        skip, page, total = 0, 0, None
        while True:
            body = {
                "P_FROM_DATE": to_api_date(slot_from),
                "P_TO_DATE": to_api_date(slot_to),
                **dataset_cfg["params"],
                "P_TAKE": str(self.page_size),
                "P_SKIP": str(skip),
                "P_SORT": "",
            }
            payload = self._post(endpoint, body)
            rows = ((payload.get("response") or {}).get("result")) or []
            if rows and total is None:
                raw_total = rows[0].get("TOTAL")
                total = int(float(raw_total)) if raw_total is not None else None
            yield PageResult(page=page, rows=rows, total=total)
            skip += self.page_size
            page += 1
            if len(rows) < self.page_size:
                break
            if total is not None and skip >= total:
                break
            self.pause()

    def pause(self) -> None:
        """The politeness pause, used between every request."""
        time.sleep(self.min_delay + random.uniform(0, self.jitter))
