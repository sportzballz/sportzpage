"""Dispatch the TDSP publisher when today's editions are still stale."""

from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
SITE_ROOT = "https://thedailysportspage.com/subscriber/current"
API_ROOT = "https://api.github.com"
EDITION_PATHS = {
    "NFL": "football/edition.json",
    "NCAAF": "ncaaf/edition.json",
    "NHL": "nhl/edition.json",
    "NBA": "nba/edition.json",
    "NCAA_MENS_HOOPS": "mens-hoops/edition.json",
    "PUZZLES": "puzzles/edition.json",
}


def includes_mlb(day: date) -> bool:
    """Mirror deploy.yml's MLB season window; no baseball edition is expected otherwise."""
    month_day = day.strftime("%m-%d")
    return "02-29" < month_day < "10-30"


def stale_editions(
    day: date,
    fetch_json: Callable[[str], dict[str, Any]],
) -> list[str]:
    paths = dict(EDITION_PATHS)
    if includes_mlb(day):
        paths["MLB"] = "edition.json"

    missing: list[str] = []

    def check(item: tuple[str, str]) -> tuple[str, bool]:
        name, path = item
        try:
            edition = fetch_json(f"{SITE_ROOT}/{path}")
            generated_at = edition.get("generated_at") or edition.get(
                "generationMetadata", {}
            ).get("generatedAt", "")
            return name, str(generated_at)[:10] != day.isoformat()
        except (HTTPError, URLError, TimeoutError, ValueError, TypeError, KeyError):
            return name, True

    with ThreadPoolExecutor(max_workers=len(paths)) as executor:
        results = executor.map(check, paths.items())
        missing.extend(name for name, is_stale in results if is_stale)
    return missing


def _json_request(
    url: str,
    *,
    token: str | None = None,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
) -> Any:
    headers = {
        "User-Agent": "TDSP-Publish-Watchdog/1.0",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
    }
    if token:
        headers.update(
            {
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                "X-GitHub-Api-Version": "2026-03-10",
            }
        )
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = Request(url, data=data, headers=headers, method=method)
    with urlopen(request, timeout=8) as response:
        body = response.read()
    return json.loads(body) if body else None


def _fetch_secret(secret_arn: str) -> str:
    import boto3

    response = boto3.client("secretsmanager").get_secret_value(SecretId=secret_arn)
    token = response.get("SecretString", "").strip()
    if not token:
        raise RuntimeError("The GitHub workflow-dispatch secret is empty")
    return token


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    day = datetime.now(EASTERN).date()
    missing = stale_editions(day, lambda url: _json_request(url))
    if not missing:
        return {"status": "current", "date": day.isoformat()}

    repository = os.environ["GITHUB_REPOSITORY"]
    token = _fetch_secret(os.environ["GITHUB_DISPATCH_SECRET_ARN"])
    runs_url = (
        f"{API_ROOT}/repos/{repository}/actions/workflows/deploy.yml/runs?"
        f"{urlencode({'branch': 'main', 'per_page': 100})}"
    )
    runs = _json_request(runs_url, token=token)
    active = [
        run
        for run in runs.get("workflow_runs", [])
        if run.get("status") in {"queued", "in_progress"}
        and datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))
        .astimezone(EASTERN)
        .date()
        == day
    ]
    if active:
        return {
            "status": "publisher_already_running",
            "date": day.isoformat(),
            "missing_editions": missing,
            "run_id": active[0].get("id"),
        }

    dispatch_url = f"{API_ROOT}/repos/{repository}/actions/workflows/deploy.yml/dispatches"
    _json_request(
        dispatch_url,
        token=token,
        method="POST",
        payload={"ref": "main"},
    )
    return {
        "status": "dispatched",
        "date": day.isoformat(),
        "missing_editions": missing,
    }
