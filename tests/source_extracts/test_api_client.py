import json
from datetime import date

import pytest
import requests

from source_extracts.api_client import DldApiClient, ThrottleSignal, to_api_date


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text or (json.dumps(payload) if payload is not None else "")

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


class FakeSession:
    """Scripted transport: pops one canned response per POST."""

    def __init__(self, post_responses, get_response=None):
        self.post_responses = list(post_responses)
        self.get_response = get_response or FakeResponse(
            text='... "consumerId":"SCRAPED-ID" ...'
        )
        self.post_bodies = []

    def post(self, url, json=None, headers=None, timeout=None):
        self.post_bodies.append((url, json, headers))
        return self.post_responses.pop(0)

    def get(self, url, timeout=None):
        if isinstance(self.get_response, Exception):
            raise self.get_response
        return self.get_response


def envelope(rows):
    return {"timeStamp": "x", "responseCode": "200", "response": {"result": rows}}


def make_rows(n, total):
    return [{"TOTAL": str(total), "ROW": i} for i in range(n)]


def test_date_format_is_us_style():
    assert to_api_date(date(2026, 6, 5)) == "06/05/2026"
    assert to_api_date(date(2026, 1, 31)) == "01/31/2026"


def test_pagination_until_total(cfg):
    session = FakeSession(
        [
            FakeResponse(payload=envelope(make_rows(1000, 2500))),
            FakeResponse(payload=envelope(make_rows(1000, 2500))),
            FakeResponse(payload=envelope(make_rows(500, 2500))),
        ]
    )
    client = DldApiClient(cfg, session=session)
    ds = cfg["datasets"]["transactions"]
    pages = list(client.fetch_slot(ds, date(2026, 6, 1), date(2026, 6, 1)))

    assert [len(p.rows) for p in pages] == [1000, 1000, 500]
    assert pages[0].total == 2500
    skips = [body["P_SKIP"] for _, body, _ in session.post_bodies]
    assert skips == ["0", "1000", "2000"]
    body = session.post_bodies[0][1]
    assert body["P_FROM_DATE"] == "06/01/2026"
    assert body["P_TAKE"] == "1000"
    assert "P_SORT" in body and "P_GROUP_ID" in body


def test_single_short_page_stops(cfg):
    session = FakeSession([FakeResponse(payload=envelope(make_rows(42, 42)))])
    client = DldApiClient(cfg, session=session)
    ds = cfg["datasets"]["transactions"]
    pages = list(client.fetch_slot(ds, date(2026, 6, 1), date(2026, 6, 1)))
    assert len(pages) == 1
    assert len(session.post_bodies) == 1


def test_empty_slot_yields_one_empty_page(cfg):
    session = FakeSession([FakeResponse(payload=envelope([]))])
    client = DldApiClient(cfg, session=session)
    ds = cfg["datasets"]["transactions"]
    pages = list(client.fetch_slot(ds, date(2026, 6, 1), date(2026, 6, 1)))
    assert len(pages) == 1
    assert pages[0].rows == []


def test_429_raises_throttle_signal(cfg):
    session = FakeSession([FakeResponse(status_code=429)])
    client = DldApiClient(cfg, session=session)
    ds = cfg["datasets"]["transactions"]
    with pytest.raises(ThrottleSignal):
        list(client.fetch_slot(ds, date(2026, 6, 1), date(2026, 6, 1)))


def test_html_response_raises_throttle_signal(cfg):
    session = FakeSession([FakeResponse(status_code=200, text="<html>captcha</html>")])
    client = DldApiClient(cfg, session=session)
    ds = cfg["datasets"]["transactions"]
    with pytest.raises(ThrottleSignal):
        list(client.fetch_slot(ds, date(2026, 6, 1), date(2026, 6, 1)))


def test_5xx_retries_then_succeeds(cfg):
    session = FakeSession(
        [
            FakeResponse(status_code=503),
            FakeResponse(payload=envelope(make_rows(1, 1))),
        ]
    )
    client = DldApiClient(cfg, session=session)
    ds = cfg["datasets"]["transactions"]
    pages = list(client.fetch_slot(ds, date(2026, 6, 1), date(2026, 6, 1)))
    assert len(pages[0].rows) == 1
    assert len(session.post_bodies) == 2


def test_consumer_id_scraped_and_cached(cfg):
    session = FakeSession([FakeResponse(payload=envelope([]))])
    client = DldApiClient(cfg, session=session)
    assert client.consumer_id() == "SCRAPED-ID"
    assert client.consumer_id() == "SCRAPED-ID"  # cached, no second scrape


def test_consumer_id_falls_back_on_scrape_failure(cfg):
    session = FakeSession([], get_response=requests.ConnectionError("down"))
    client = DldApiClient(cfg, session=session)
    assert client.consumer_id() == "FALLBACK-ID"


def test_headers_carry_consumer_id(cfg):
    session = FakeSession([FakeResponse(payload=envelope([]))])
    client = DldApiClient(cfg, session=session)
    ds = cfg["datasets"]["transactions"]
    list(client.fetch_slot(ds, date(2026, 6, 1), date(2026, 6, 1)))
    _, _, headers = session.post_bodies[0]
    assert headers["consumer-id"] == "SCRAPED-ID"
    assert headers["AppUser"] == ""
