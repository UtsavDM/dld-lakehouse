import json
from datetime import date

from source_extracts.watermarks import WatermarkStore


def test_get_returns_none_initially(tmp_path):
    store = WatermarkStore(tmp_path)
    assert store.get("transactions") is None


def test_advance_and_get(tmp_path):
    store = WatermarkStore(tmp_path)
    store.advance("transactions", date(2026, 3, 15))
    assert store.get("transactions") == date(2026, 3, 15)


def test_never_moves_backwards(tmp_path):
    store = WatermarkStore(tmp_path)
    store.advance("transactions", date(2026, 3, 15))
    store.advance("transactions", date(2026, 2, 1))  # lookback re-download
    assert store.get("transactions") == date(2026, 3, 15)


def test_datasets_are_independent(tmp_path):
    store = WatermarkStore(tmp_path)
    store.advance("transactions", date(2026, 3, 15))
    assert store.get("rents") is None


def test_no_tmp_file_left_behind(tmp_path):
    store = WatermarkStore(tmp_path)
    store.advance("transactions", date(2026, 3, 15))
    assert not list(tmp_path.glob("*.tmp"))


def test_log_run_appends_jsonl(tmp_path):
    store = WatermarkStore(tmp_path)
    store.log_run(job="catch-up", dataset="transactions", rows=10, status="ok")
    store.log_run(job="lookback", dataset="rents", rows=5, status="ok")
    lines = store.runs_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    assert first["job"] == "catch-up"
    assert "logged_at" in first
