"""Prepare a cryptogram-only revision of an existing daily FUN! edition."""

import argparse
import copy
import json
from datetime import date, datetime
from pathlib import Path

from src.puzzles.generator import ARCHIVE_REVISION, _cryptogram, render_puzzle_page
from src.puzzles.sports_quotes import daily_sports_quote, quote_signature


def prepare(day: date, edition: dict, history: dict, output: Path) -> bool:
    if str(edition.get("edition_date", ""))[:10] != day.isoformat():
        raise ValueError("Live FUN! edition is not for the requested date")
    if int(edition.get("archive_revision", 0)) >= ARCHIVE_REVISION:
        return False  # A retry must not replace today's already revised quote.
    used = {
        signature
        for record in history.get("records", [])
        for signature in record.get("text_signatures", [])
    }
    used.add(quote_signature(edition["cryptogram"]["answer"]))
    selected = daily_sports_quote(day, used_signatures=used)
    revised = copy.deepcopy(edition)
    revised["cryptogram"] = _cryptogram(day, selected["quote"], selected["attribution"])
    revised["archive_revision"] = ARCHIVE_REVISION

    context = copy.deepcopy(revised)
    context["edition_date"] = date.fromisoformat(context["edition_date"][:10])
    context["generated_at"] = datetime.fromisoformat(context["generated_at"])
    if context.get("yesterday") and isinstance(context["yesterday"].get("date"), str):
        context["yesterday"]["date"] = date.fromisoformat(context["yesterday"]["date"][:10])
    render_puzzle_page(context, output / "current")
    # Keep the original edition metadata and timestamps byte-for-byte in value.
    (output / "current/edition.json").write_text(json.dumps(revised, indent=2), encoding="utf-8")
    archived = copy.deepcopy(revised)
    archived["comic"]["image"] = (
        f"/subscriber/archive/puzzles/{day}/revision-{ARCHIVE_REVISION}/sportzballz-{day}.png"
    )
    record = next((r for r in history.setdefault("records", []) if r.get("date") == str(day)), None)
    if record is None:
        record = {"date": str(day), "text_signatures": []}
        history["records"].append(record)
    record["text_signatures"] = sorted(set(record.get("text_signatures", [])) | {
        quote_signature(edition["cryptogram"]["answer"]), quote_signature(selected["quote"])
    })
    (output / "archive.json").write_text(json.dumps(archived, indent=2), encoding="utf-8")
    (output / "history.json").write_text(json.dumps(history, indent=2), encoding="utf-8")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    parser.add_argument("--edition", type=Path, required=True)
    parser.add_argument("--history", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    changed = prepare(args.date, json.loads(args.edition.read_text()),
                      json.loads(args.history.read_text()), args.output)
    print("updated" if changed else "already updated")
