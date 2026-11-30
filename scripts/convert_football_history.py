from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

SECTION_HEADING = "National Football League History"
EVENT_PATTERN = re.compile(r"^(\d{4})-(\d{2})-(\d{2})\s+(.+)$")


def convert(source: Path) -> dict:
    lines = source.read_text(encoding="utf-8").splitlines()
    section_starts = [
        index for index, line in enumerate(lines) if line.startswith(SECTION_HEADING)
    ]
    events = []
    for start in section_starts:
        end = next(
            (
                index
                for index in range(start + 1, len(lines))
                if lines[index].startswith("Previous ")
            ),
            len(lines),
        )
        for line in lines[start:end]:
            match = EVENT_PATTERN.match(line.strip())
            if not match:
                continue
            year, month, day, description = match.groups()
            events.append(
                {
                    "date": f"{year}-{month}-{day}",
                    "year": int(year),
                    "month": int(month),
                    "day": int(day),
                    "description": description.strip(),
                }
            )

    identities = {(event["date"], event["description"]) for event in events}
    if len(events) != len(identities):
        raise ValueError("Source contains duplicate dated events")
    return {
        "title": "This Week in Football",
        "source": "User-supplied On This DaySearch research export",
        "event_count": len(events),
        "events": sorted(events, key=lambda event: (event["month"], event["day"], event["year"])),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert NFL On This Day research to JSON")
    parser.add_argument("source", type=Path)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/history/football.json"),
    )
    args = parser.parse_args()
    payload = convert(args.source)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {payload['event_count']} football history events to {args.output}")


if __name__ == "__main__":
    main()
