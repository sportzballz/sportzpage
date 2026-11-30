from __future__ import annotations

import argparse
import json
import subprocess
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")


def _value(item: dict[str, Any], name: str, default: str = "unknown") -> str:
    value = item.get(name, {})
    return str(value.get("S", value.get("N", default)))


def _load(profile: str, table: str) -> list[dict[str, Any]]:
    result = subprocess.run(
        [
            "aws",
            "dynamodb",
            "scan",
            "--table-name",
            table,
            "--profile",
            profile,
            "--output",
            "json",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return list(json.loads(result.stdout).get("Items", []))


def _time_period(hour: int) -> str:
    if 5 <= hour < 12:
        return "Morning"
    if 12 <= hour < 17:
        return "Afternoon"
    if 17 <= hour < 24:
        return "Evening"
    return "Overnight"


def summarize(items: list[dict[str, Any]], days: int) -> dict[str, Any]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)  # noqa: UP017
    events = []
    for item in items:
        try:
            occurred = datetime.fromisoformat(_value(item, "occurred_at").replace("Z", "+00:00"))
        except ValueError:
            continue
        if occurred >= cutoff:
            events.append((item, occurred))

    subscribers = {_value(item, "subscriber_id") for item, _ in events}
    sessions = {
        (_value(item, "subscriber_id"), _value(item, "session_id")) for item, _ in events
    }
    active_dates: dict[str, set[str]] = defaultdict(set)
    for item, occurred in events:
        active_dates[_value(item, "subscriber_id")].add(
            occurred.astimezone(EASTERN).date().isoformat()
        )
    active_day_bands = Counter()
    for dates in active_dates.values():
        count = len(dates)
        if count == 1:
            band = "1 day"
        elif count <= 3:
            band = "2-3 days"
        elif count <= 6:
            band = "4-6 days"
        else:
            band = "7+ days"
        active_day_bands[band] += 1

    return {
        "window_days": days,
        "page_views": len(events),
        "active_subscribers": len(subscribers),
        "sessions": len(sessions),
        "views_per_active_subscriber": (
            round(len(events) / len(subscribers), 1) if subscribers else 0
        ),
        "sessions_per_active_subscriber": (
            round(len(sessions) / len(subscribers), 1) if subscribers else 0
        ),
        "active_day_frequency": dict(active_day_bands),
        "pages": dict(Counter(_value(item, "page_path") for item, _ in events).most_common()),
        "sports": dict(Counter(_value(item, "page_category") for item, _ in events).most_common()),
        "markets": dict(Counter(_value(item, "market") for item, _ in events).most_common()),
        "time_of_day_eastern": dict(
            Counter(_time_period(occurred.astimezone(EASTERN).hour) for _, occurred in events)
        ),
        "hour_eastern": dict(
            sorted(Counter(occurred.astimezone(EASTERN).hour for _, occurred in events).items())
        ),
        "devices": dict(Counter(_value(item, "device") for item, _ in events).most_common()),
        "platforms": dict(Counter(_value(item, "platform") for item, _ in events).most_common()),
        "locations": dict(
            Counter(
                ", ".join(
                    value
                    for value in (
                        _value(item, "city"),
                        _value(item, "region"),
                        _value(item, "country"),
                    )
                    if value != "unknown"
                )
                or "unknown"
                for item, _ in events
            ).most_common(20)
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Summarize pseudonymous TDSP subscriber usage")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--profile", default="openclaw-agent")
    parser.add_argument("--table", default="thedailysportspage-subscriber-analytics")
    args = parser.parse_args()
    print(json.dumps(summarize(_load(args.profile, args.table), args.days), indent=2))


if __name__ == "__main__":
    main()
