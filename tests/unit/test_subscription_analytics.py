from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from scripts.subscription_analytics_report import summarize

ROOT = Path(__file__).resolve().parents[2]


def _event(subscriber: str, session: str, path: str, category: str) -> dict:
    return {
        "subscriber_id": {"S": subscriber},
        "session_id": {"S": session},
        "occurred_at": {"S": datetime.now(timezone.utc).isoformat()},  # noqa: UP017
        "page_path": {"S": path},
        "page_category": {"S": category},
        "market": {"S": "philadelphia"},
        "device": {"S": "mobile"},
        "platform": {"S": "ios"},
        "city": {"S": "Philadelphia"},
        "region": {"S": "PA"},
        "country": {"S": "US"},
    }


def test_report_counts_subscribers_sessions_and_pages() -> None:
    report = summarize(
        [
            _event("reader-a", "session-1", "/subscriber/current/football/", "nfl"),
            _event("reader-a", "session-1", "/subscriber/current/puzzles/", "puzzles"),
            _event("reader-b", "session-2", "/subscriber/current/football/", "nfl"),
        ],
        30,
    )

    assert report["active_subscribers"] == 2
    assert report["sessions"] == 2
    assert report["page_views"] == 3
    assert report["sports"] == {"nfl": 2, "puzzles": 1}


def test_analytics_assets_and_privacy_disclosure_exist() -> None:
    client = (ROOT / "static/js/subscriber-analytics.js").read_text()
    lambda_source = (ROOT / "terraform/functions/analytics.js").read_text()
    access = (ROOT / "terraform/functions/access.js").read_text()
    assembler = (ROOT / "scripts/assemble_subscription_site.py").read_text()

    assert 'page_path: window.location.pathname' in client
    assert 'startsWith("/subscriber/")' in client
    assert "TDSP-Analytics" in access
    assert "timingSafeEqual" in lambda_source
    assert 'pagePath.startsWith("/subscriber/")' in lambda_source
    assert "Raw network addresses are not stored" in assembler


def test_daily_digest_is_scheduled_in_eastern_time() -> None:
    terraform = (ROOT / "terraform/analytics.tf").read_text()
    digest = (ROOT / "terraform/functions/analytics_digest.py").read_text()

    assert 'schedule_expression          = "cron(0 8 * * ? *)"' in terraform
    assert 'schedule_expression_timezone = "America/New_York"' in terraform
    assert 'REPORT_DAYS     = "30"' in terraform
    assert "SES.send_email" in digest
    assert "Approximate locations" in digest
    assert "Subscriber-by-subscriber activity" in digest
    assert 'page_counts.most_common(8)' in digest
    assert 'subscriber_id[:12]' in digest
