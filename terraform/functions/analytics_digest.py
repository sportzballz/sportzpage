from __future__ import annotations

import html
import os
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import boto3


TABLE_NAME = os.environ["ANALYTICS_TABLE"]
REPORT_EMAIL = os.environ["REPORT_EMAIL"]
REPORT_DAYS = int(os.environ.get("REPORT_DAYS", "30"))
EASTERN = ZoneInfo("America/New_York")
DYNAMODB = boto3.resource("dynamodb")
SES = boto3.client("sesv2")


def _scan() -> list[dict]:
    table = DYNAMODB.Table(TABLE_NAME)
    items: list[dict] = []
    kwargs: dict = {}
    while True:
        response = table.scan(**kwargs)
        items.extend(response.get("Items", []))
        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            return items
        kwargs["ExclusiveStartKey"] = last_key


def _period(hour: int) -> str:
    if 5 <= hour < 12:
        return "Morning"
    if 12 <= hour < 17:
        return "Afternoon"
    if 17 <= hour < 24:
        return "Evening"
    return "Overnight"


def summarize(items: list[dict], days: int) -> dict:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    events: list[tuple[dict, datetime]] = []
    for item in items:
        try:
            occurred = datetime.fromisoformat(str(item["occurred_at"]).replace("Z", "+00:00"))
        except (KeyError, TypeError, ValueError):
            continue
        if occurred >= cutoff:
            events.append((item, occurred))

    subscribers = {str(item.get("subscriber_id", "unknown")) for item, _ in events}
    sessions = {
        (str(item.get("subscriber_id", "unknown")), str(item.get("session_id", "unknown")))
        for item, _ in events
    }
    active_dates: dict[str, set[str]] = defaultdict(set)
    for item, occurred in events:
        active_dates[str(item.get("subscriber_id", "unknown"))].add(
            occurred.astimezone(EASTERN).date().isoformat()
        )

    frequency = Counter()
    for dates in active_dates.values():
        count = len(dates)
        band = "1 day" if count == 1 else "2-3 days" if count <= 3 else "4-6 days" if count <= 6 else "7+ days"
        frequency[band] += 1

    def count(field: str, limit: int | None = None) -> dict:
        pairs = Counter(str(item.get(field, "unknown")) for item, _ in events).most_common(limit)
        return dict(pairs)

    locations = Counter()
    for item, _ in events:
        location = ", ".join(
            str(item.get(key)) for key in ("city", "region", "country") if item.get(key) not in (None, "", "unknown")
        )
        locations[location or "unknown"] += 1

    subscriber_events: dict[str, list[tuple[dict, datetime]]] = defaultdict(list)
    for item, occurred in events:
        subscriber_events[str(item.get("subscriber_id", "unknown"))].append((item, occurred))

    subscriber_breakdown = []
    for subscriber_id, activity in subscriber_events.items():
        activity.sort(key=lambda entry: entry[1], reverse=True)
        page_counts = Counter(str(item.get("page_path", "unknown")) for item, _ in activity)
        session_ids = {str(item.get("session_id", "unknown")) for item, _ in activity}
        active_days = {occurred.astimezone(EASTERN).date().isoformat() for _, occurred in activity}
        latest_item, latest_at = activity[0]
        location = ", ".join(
            str(latest_item.get(key))
            for key in ("city", "region", "country")
            if latest_item.get(key) not in (None, "", "unknown")
        )
        subscriber_breakdown.append(
            {
                "subscriber": subscriber_id[:12],
                "page_views": len(activity),
                "sessions": len(session_ids),
                "active_days": len(active_days),
                "last_visit": latest_at.astimezone(EASTERN).strftime("%b %-d, %Y at %-I:%M %p ET"),
                "last_visit_timestamp": latest_at.timestamp(),
                "pages": dict(page_counts.most_common(8)),
                "platform": str(latest_item.get("platform", "unknown")),
                "device": str(latest_item.get("device", "unknown")),
                "location": location or "unknown",
            }
        )
    subscriber_breakdown.sort(key=lambda entry: entry["last_visit_timestamp"], reverse=True)
    for entry in subscriber_breakdown:
        entry.pop("last_visit_timestamp")

    return {
        "page_views": len(events),
        "active_subscribers": len(subscribers),
        "sessions": len(sessions),
        "views_per_subscriber": round(len(events) / len(subscribers), 1) if subscribers else 0,
        "sessions_per_subscriber": round(len(sessions) / len(subscribers), 1) if subscribers else 0,
        "active_day_frequency": dict(frequency),
        "sports": count("page_category"),
        "pages": count("page_path", 15),
        "markets": count("market"),
        "time_of_day": dict(Counter(_period(occurred.astimezone(EASTERN).hour) for _, occurred in events)),
        "devices": count("device"),
        "platforms": count("platform"),
        "locations": dict(locations.most_common(15)),
        "subscriber_breakdown": subscriber_breakdown,
    }


def _rows(values: dict) -> str:
    if not values:
        return '<tr><td colspan="2">No activity yet</td></tr>'
    return "".join(
        f"<tr><td>{html.escape(str(label))}</td><td style=\"text-align:right\">{value}</td></tr>"
        for label, value in values.items()
    )


def _section(title: str, values: dict) -> str:
    return f"<h2>{html.escape(title)}</h2><table style=\"border-collapse:collapse;width:100%;max-width:640px\">{_rows(values)}</table>"


def _text_section(title: str, values: dict) -> str:
    lines = [title]
    lines.extend(f"  {label}: {value}" for label, value in values.items())
    if not values:
        lines.append("  No activity yet")
    return "\n".join(lines)


def _subscriber_html(subscribers: list[dict]) -> str:
    if not subscribers:
        return "<h2>Subscriber-by-subscriber activity</h2><p>No subscriber activity yet.</p>"
    blocks = []
    for subscriber in subscribers:
        details = (
            f"{subscriber['page_views']} views · {subscriber['sessions']} sessions · "
            f"{subscriber['active_days']} active days<br>"
            f"Last visit: {html.escape(subscriber['last_visit'])}<br>"
            f"Device: {html.escape(subscriber['platform'])} / {html.escape(subscriber['device'])}<br>"
            f"Approximate location: {html.escape(subscriber['location'])}"
        )
        blocks.append(
            '<div style="margin:0 0 18px;padding:12px;border:1px solid #ddd">'
            f"<h3 style=\"margin:0 0 6px\">Anonymous subscriber {html.escape(subscriber['subscriber'])}</h3>"
            f"<p style=\"margin:0 0 8px\">{details}</p>"
            '<table style="border-collapse:collapse;width:100%;max-width:640px">'
            + _rows(subscriber["pages"])
            + "</table></div>"
        )
    return "<h2>Subscriber-by-subscriber activity</h2>" + "".join(blocks)


def _subscriber_text(subscribers: list[dict]) -> str:
    if not subscribers:
        return "Subscriber-by-subscriber activity\n  No subscriber activity yet"
    blocks = ["Subscriber-by-subscriber activity"]
    for subscriber in subscribers:
        blocks.append(
            f"Anonymous subscriber {subscriber['subscriber']}\n"
            f"  Views: {subscriber['page_views']} | Sessions: {subscriber['sessions']} | Active days: {subscriber['active_days']}\n"
            f"  Last visit: {subscriber['last_visit']}\n"
            f"  Device: {subscriber['platform']} / {subscriber['device']}\n"
            f"  Approximate location: {subscriber['location']}\n"
            + "\n".join(f"  {path}: {views} views" for path, views in subscriber["pages"].items())
        )
    return "\n\n".join(blocks)


def handler(_event, _context):
    report = summarize(_scan(), REPORT_DAYS)
    date_label = datetime.now(EASTERN).strftime("%B %-d, %Y")
    subject = f"TDSP Subscriber Analytics — {date_label}"
    summary = {
        "Page views": report["page_views"],
        "Active subscribers": report["active_subscribers"],
        "Sessions": report["sessions"],
        "Views per active subscriber": report["views_per_subscriber"],
        "Sessions per active subscriber": report["sessions_per_subscriber"],
    }
    sections = [
        ("30-day summary", summary),
        ("Active-day frequency", report["active_day_frequency"]),
        ("Sports", report["sports"]),
        ("Most-read pages", report["pages"]),
        ("Markets", report["markets"]),
        ("Time of day (Eastern)", report["time_of_day"]),
        ("Devices", report["devices"]),
        ("Platforms", report["platforms"]),
        ("Approximate locations", report["locations"]),
    ]
    html_body = (
        '<div style="font-family:Georgia,serif;color:#171717;line-height:1.45">'
        f"<h1>The Daily Sports Page</h1><p>Subscriber activity for the rolling {REPORT_DAYS}-day period ending {date_label}.</p>"
        + "".join(_section(title, values) for title, values in sections)
        + _subscriber_html(report["subscriber_breakdown"])
        + '<p style="color:#666;font-size:12px">Subscriber identifiers are pseudonymous. Locations are approximate.</p></div>'
    )
    text_body = (
        f"THE DAILY SPORTS PAGE\nSubscriber activity for the rolling {REPORT_DAYS}-day period ending {date_label}.\n\n"
        + "\n\n".join(_text_section(title, values) for title, values in sections)
        + "\n\n"
        + _subscriber_text(report["subscriber_breakdown"])
        + "\n\nSubscriber identifiers are pseudonymous. Locations are approximate.\n"
    )
    SES.send_email(
        FromEmailAddress=REPORT_EMAIL,
        Destination={"ToAddresses": [REPORT_EMAIL]},
        Content={"Simple": {"Subject": {"Data": subject}, "Body": {"Text": {"Data": text_body}, "Html": {"Data": html_body}}}},
    )
    return {"sent": True, "active_subscribers": report["active_subscribers"], "page_views": report["page_views"]}
