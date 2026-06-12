from datetime import date

from source_extracts.slots import lookback_slots, pending_slots


TODAY = date(2026, 6, 12)


def test_no_watermark_starts_jan_1():
    slots = pending_slots(None, today=TODAY)
    assert slots[0] == date(2026, 1, 1)
    assert slots[-1] == date(2026, 6, 11)  # yesterday, never today
    assert len(slots) == 162


def test_resumes_after_watermark():
    slots = pending_slots(date(2026, 6, 8), today=TODAY)
    assert slots == [date(2026, 6, 9), date(2026, 6, 10), date(2026, 6, 11)]


def test_up_to_date_returns_empty():
    assert pending_slots(date(2026, 6, 11), today=TODAY) == []


def test_previous_year_watermark_restarts_jan_1(caplog):
    slots = pending_slots(date(2025, 12, 20), today=TODAY)
    assert slots[0] == date(2026, 1, 1)
    assert "unrecoverable" in caplog.text


def test_jan_1_has_nothing_pending():
    assert pending_slots(None, today=date(2026, 1, 1)) == []


def test_lookback_excludes_today():
    slots = lookback_slots(7, today=TODAY)
    assert slots[0] == date(2026, 6, 5)
    assert slots[-1] == date(2026, 6, 11)  # yesterday
    assert len(slots) == 7


def test_lookback_clamps_to_year_start():
    slots = lookback_slots(7, today=date(2026, 1, 3))
    assert slots == [date(2026, 1, 1), date(2026, 1, 2)]


def test_lookback_empty_on_jan_1():
    assert lookback_slots(7, today=date(2026, 1, 1)) == []
