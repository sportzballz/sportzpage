from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path


MODULE_PATH = Path(__file__).parents[2] / "terraform/functions/publish_watchdog.py"
SPEC = importlib.util.spec_from_file_location("publish_watchdog", MODULE_PATH)
assert SPEC and SPEC.loader
publish_watchdog = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(publish_watchdog)


def test_stale_editions_omits_mlb_out_of_season():
    day = date(2026, 12, 9)
    paths = []

    def current(_url):
        paths.append(_url)
        return {"generated_at": "2026-12-09T06:00:00-05:00"}

    assert publish_watchdog.stale_editions(day, current) == []
    assert "https://thedailysportspage.com/subscriber/current/edition.json" not in paths


def test_stale_editions_includes_mlb_in_season():
    day = date(2026, 6, 1)
    paths = []

    def current(_url):
        paths.append(_url)
        return {"generated_at": "2026-06-01T06:00:00-04:00"}

    assert publish_watchdog.stale_editions(day, current) == []
    assert "https://thedailysportspage.com/subscriber/current/edition.json" in paths


def test_stale_editions_treats_missing_or_unreadable_data_as_stale():
    day = date(2026, 12, 9)

    def unavailable(_url):
        raise TimeoutError("temporary origin error")

    assert publish_watchdog.stale_editions(day, unavailable) == [
        "NFL",
        "NCAAF",
        "NHL",
        "NBA",
        "NCAA_MENS_HOOPS",
        "PUZZLES",
    ]
