"""Date-stable rotation of locally reviewed, rights-cleared sports quotations."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

QUOTE_LIBRARY = Path(__file__).resolve().parents[2] / "data/puzzles/sports-quotes.json"


def quote_signature(quote: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", " ", quote.casefold()).strip()
    return "cryptogram:" + hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def daily_sports_quote(
    day: date, library: Path = QUOTE_LIBRARY, *, used_signatures: set[str] | None = None
) -> dict[str, str]:
    records: list[dict[str, Any]] = json.loads(library.read_text(encoding="utf-8"))
    if not records:
        raise ValueError("Sports quote library is empty")
    ids: set[str] = set()
    quotes: set[str] = set()
    for record in records:
        if not all(record.get(key) for key in ("id", "quote", "attribution", "source_url", "rights")):
            raise ValueError("Sports quotes require an ID, quote, attribution, source and rights")
        if record["rights"] not in {"public-domain-us", "licensed"}:
            raise ValueError(f"Unrecognized quote rights: {record['id']}")
        quote = record["quote"].strip()
        if not 8 <= len(quote.split()) <= 18 or not any(char.isascii() and char.isalpha() for char in quote):
            raise ValueError(f"Invalid cryptogram length or letters: {record['id']}")
        if record["id"] in ids or quote.casefold() in quotes:
            raise ValueError(f"Duplicate sports quote: {record['id']}")
        ids.add(record["id"])
        quotes.add(quote.casefold())
    # Start at a date-stable pseudo-random position and skip all published quotes.
    # Never silently wrap to a previously published quote when the bank runs out.
    records.sort(key=lambda record: record["id"])
    start = int.from_bytes(hashlib.sha256(day.isoformat().encode()).digest()[:8], "big") % len(records)
    used = used_signatures or set()
    for offset in range(len(records)):
        selected = records[(start + offset) % len(records)]
        if quote_signature(selected["quote"]) not in used:
            return {"quote": selected["quote"].strip(), "attribution": selected["attribution"]}
    raise ValueError("Sports quote bank exhausted; add rights-cleared quotes before publishing")
