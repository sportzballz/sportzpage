import json
from datetime import date

import pytest

from scripts.refresh_sports_cryptogram import prepare
from src.puzzles.generator import _offline_daily_content, puzzle_page


def test_refresh_changes_only_cryptogram_and_revision(tmp_path) -> None:
    day = date(2026, 12, 24)
    original = json.loads(json.dumps(puzzle_page(day, _offline_daily_content(day)), default=str))
    original["archive_revision"] = 11
    history = {"records": []}
    assert prepare(day, original, history, tmp_path)
    revised = json.loads((tmp_path / "current/edition.json").read_text())
    assert revised["cryptogram"] != original["cryptogram"]
    assert revised["cryptogram"]["attribution"] != "Daily Sports Page Staff"
    assert {k: v for k, v in revised.items() if k not in {"cryptogram", "archive_revision"}} == {
        k: v for k, v in original.items() if k not in {"cryptogram", "archive_revision"}
    }
    assert (tmp_path / "current/index.html").is_file()
    assert len(history["records"][0]["text_signatures"]) == 2
    assert not prepare(day, revised, history, tmp_path)


def test_refresh_refuses_wrong_date(tmp_path) -> None:
    with pytest.raises(ValueError, match="not for"):
        prepare(date(2026, 12, 24), {"edition_date": "2026-12-23"}, {}, tmp_path)
