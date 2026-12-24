import json
from datetime import date, timedelta

import pytest

from src.puzzles.generator import _offline_daily_content, puzzle_page
from src.puzzles.sports_quotes import QUOTE_LIBRARY, daily_sports_quote, quote_signature


def test_quote_rotation_is_stable_and_attributed() -> None:
    records = json.loads(QUOTE_LIBRARY.read_text(encoding="utf-8"))
    start = date(2026, 12, 24)
    used = set()
    selections = []
    for i in range(min(50, len(records))):
        selected = daily_sports_quote(start + timedelta(days=i), used_signatures=used)
        selections.append(selected)
        used.add(quote_signature(selected["quote"]))
    assert len(used) == len(selections)
    assert daily_sports_quote(start) == selections[0]
    content = _offline_daily_content(start)
    content["cryptogram"] = selections[0]
    page = puzzle_page(start, content)
    assert page["cryptogram"]["answer"] == selections[0]["quote"].upper()
    assert page["cryptogram"]["attribution"] == selections[0]["attribution"]


def test_rejects_unlicensed_or_incomplete_quote(tmp_path) -> None:
    library = tmp_path / "quotes.json"
    library.write_text(json.dumps([{
        "id": "test", "quote": "A sports quotation with enough words for this test.",
        "attribution": "Test", "source_url": "https://example.com", "rights": "unknown",
    }]), encoding="utf-8")
    with pytest.raises(ValueError, match="rights"):
        daily_sports_quote(date(2026, 12, 24), library)


def test_exhausted_bank_never_recycles(tmp_path) -> None:
    library = tmp_path / "quotes.json"
    quote = "A sports quotation with enough words for this test."
    library.write_text(json.dumps([{
        "id": "test", "quote": quote, "attribution": "Test",
        "source_url": "https://example.com", "rights": "licensed",
    }]), encoding="utf-8")
    with pytest.raises(ValueError, match="exhausted"):
        daily_sports_quote(date(2026, 12, 24), library, used_signatures={quote_signature(quote)})
