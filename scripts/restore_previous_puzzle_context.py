#!/usr/bin/env python3
"""Seed a same-day puzzle retry from its immutable edition's prior answers."""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path
from typing import Any


def edition_date(edition: dict[str, Any]) -> date:
    value = (edition.get("edition") or {}).get("date") or edition.get("edition_date")
    if not value:
        raise ValueError("Puzzle edition has no edition date")
    return date.fromisoformat(str(value)[:10])


def previous_context(source: dict[str, Any], target_date: date) -> dict[str, Any]:
    source_date = edition_date(source)
    if source_date < target_date:
        return source
    if source_date > target_date:
        raise ValueError(
            f"Puzzle edition {source_date} is newer than target {target_date}"
        )

    yesterday = source.get("yesterday")
    if not yesterday:
        return source
    prior_date = date.fromisoformat(str(yesterday["date"])[:10])
    if prior_date >= target_date:
        raise ValueError("Same-day edition has invalid yesterday-answer date")
    return {
        "edition_date": prior_date.isoformat(),
        "chess": {"solution": yesterday.get("chess")},
        "bridge": {"answer": yesterday.get("bridge")},
        "cryptogram": {"answer": yesterday.get("cryptogram")},
        "jumble": {"final_answer": yesterday.get("jumble")},
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("target_date", type=date.fromisoformat)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()

    source = json.loads(args.source.read_text(encoding="utf-8"))
    prior = previous_context(source, args.target_date)
    args.output.write_text(json.dumps(prior, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
