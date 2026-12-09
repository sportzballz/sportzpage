from __future__ import annotations

from datetime import date

from scripts.restore_previous_puzzle_context import previous_context


def test_same_day_retry_uses_answers_preserved_in_immutable_edition():
    archived = {
        "edition_date": "2026-12-09",
        "yesterday": {
            "date": "2026-12-08",
            "chess": "Rb6",
            "bridge": "1♠",
            "cryptogram": "A Crooked Pennant Knows The Wind Better Than A Perfect Plan.",
            "jumble": "HOOP",
        },
    }

    assert previous_context(archived, date(2026, 12, 9)) == {
        "edition_date": "2026-12-08",
        "chess": {"solution": "Rb6"},
        "bridge": {"answer": "1♠"},
        "cryptogram": {
            "answer": "A Crooked Pennant Knows The Wind Better Than A Perfect Plan."
        },
        "jumble": {"final_answer": "HOOP"},
    }


def test_older_current_edition_remains_a_valid_previous_edition():
    yesterday = {"edition_date": "2026-12-08", "chess": {"solution": "Rb6"}}

    assert previous_context(yesterday, date(2026, 12, 9)) is yesterday


def test_same_day_edition_without_yesterday_answers_is_returned_unchanged():
    edition = {"edition_date": "2026-12-09", "yesterday": None}

    assert previous_context(edition, date(2026, 12, 9)) is edition
