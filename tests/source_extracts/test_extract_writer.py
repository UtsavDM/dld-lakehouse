import gzip
import json
from datetime import date

import pytest

from source_extracts.extract_writer import ExtractWriter


def test_writes_envelope_lines(tmp_path):
    writer = ExtractWriter(tmp_path)
    pages = [[{"TOTAL": "3", "A": 1}, {"TOTAL": "3", "A": 2}], [{"TOTAL": "3", "A": 3}]]
    path = writer.write_slot_fetch(
        "transactions", date(2026, 6, 1), "20260612T000000Z", pages
    )

    assert path.name == "fetch_ts=20260612T000000Z.jsonl.gz"
    assert "slot_date=2026-06-01" in str(path.parent)
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        lines = [json.loads(line) for line in fh]
    assert len(lines) == 3
    assert lines[0]["dataset"] == "transactions"
    assert lines[0]["slot_date"] == "2026-06-01"
    assert lines[0]["page"] == 0
    assert lines[2]["page"] == 1
    assert lines[0]["record"] == {"TOTAL": "3", "A": 1}


def test_empty_day_lands_zero_line_file(tmp_path):
    writer = ExtractWriter(tmp_path)
    path = writer.write_slot_fetch(
        "transactions", date(2026, 6, 1), "20260612T000000Z", [[]]
    )
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        assert fh.read() == ""


def test_refuses_to_overwrite(tmp_path):
    writer = ExtractWriter(tmp_path)
    writer.write_slot_fetch("transactions", date(2026, 6, 1), "20260612T000000Z", [[]])
    with pytest.raises(FileExistsError):
        writer.write_slot_fetch(
            "transactions", date(2026, 6, 1), "20260612T000000Z", [[]]
        )


def test_redownload_lands_separate_file(tmp_path):
    writer = ExtractWriter(tmp_path)
    writer.write_slot_fetch("transactions", date(2026, 6, 1), "20260612T000000Z", [[]])
    writer.write_slot_fetch("transactions", date(2026, 6, 1), "20260612T010000Z", [[]])
    slot_dir = writer.slot_dir("transactions", date(2026, 6, 1))
    assert len(list(slot_dir.glob("*.jsonl.gz"))) == 2


def test_no_tmp_file_left_behind(tmp_path):
    writer = ExtractWriter(tmp_path)
    writer.write_slot_fetch("transactions", date(2026, 6, 1), "20260612T000000Z", [[]])
    assert not list(tmp_path.rglob("*.tmp"))
