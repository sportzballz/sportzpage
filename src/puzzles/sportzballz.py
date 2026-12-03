from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime
from typing import Any

import requests
from bs4 import BeautifulSoup


# These are the currently live daily-pick pages. MLB and WNBA are seasonal
# archives at the source during the winter; NFL and NCAAF weekly picks are not
# eligible for a Pick of the Day unless the source also publishes a same-day
# daily pick.
PICK_PAGES = {
    "NBA": "https://sportzballz.io/nba/",
    "NFL": "https://sportzballz.io/nfl/",
    "NCAAF": "https://sportzballz.io/ncaaf/",
    "NHL": "https://sportzballz.io/nhl/",
    "Hoopz": "https://sportzballz.io/ncaambb/",
}

_DATE_RE = re.compile(r"\b[A-Za-z]{3},?\s+([A-Za-z]{3})\s+(\d{1,2})\b")
_EV_RE = re.compile(r"([+-]?\d+(?:\.\d+)?)%\s*EV\b", re.IGNORECASE)
_PROB_RE = re.compile(r"(\d+(?:\.\d+)?)%\s*probability\b", re.IGNORECASE)


def _fetch_pick(sport: str, url: str, edition_date: date) -> dict[str, Any] | None:
    response = requests.get(
        url,
        timeout=8,
        headers={"User-Agent": "TheDailySportsPage/1.0 (daily pick attribution)"},
    )
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    card = soup.find("section", attrs={"aria-label": "Ballz Pick of the Day"})
    if card is None:
        return None

    pieces = [node.get_text(" ", strip=True) for node in card.find_all(["h2", "p", "small"])]
    if len(pieces) < 3:
        return None
    selection, matchup_and_date, market_and_value = pieces[:3]
    date_match = _DATE_RE.search(matchup_and_date)
    if not date_match:
        return None
    try:
        pick_date = date(
            edition_date.year,
            datetime.strptime(date_match.group(1), "%b").month,
            int(date_match.group(2)),
        )
    except ValueError:
        return None
    # Only use picks for this edition's calendar day. This rejects stale cards
    # and prevents future weekly NFL/NCAAF recommendations from being shown as
    # today's slate.
    if pick_date != edition_date:
        return None
    if len(pieces) >= 4 and not re.search(r"\bPENDING\b", pieces[3], re.IGNORECASE):
        return None

    expected_value = _EV_RE.search(market_and_value)
    if not expected_value:
        return None
    probability = _PROB_RE.search(market_and_value)
    market, _, odds = market_and_value.partition("·")
    return {
        "sport": sport,
        "selection": selection,
        "matchup": matchup_and_date.split("·", 1)[0].strip(),
        "game_time": matchup_and_date.split("·", 1)[1].strip() if "·" in matchup_and_date else "",
        "market": market.strip(),
        "odds": odds.split("·", 1)[0].strip(),
        "probability": float(probability.group(1)) if probability else None,
        "expected_value_pct": float(expected_value.group(1)),
        "source_url": url,
        "edition_date": edition_date.isoformat(),
    }


def best_daily_pick(edition_date: date) -> dict[str, Any] | None:
    """Return the highest-EV same-day official Ballz Pick, or None if absent.

    Individual sport failures are ignored so this secondary feature cannot
    break the main TDSP publication. The source site's featured pick is
    authoritative; we compare its displayed EV rather than inventing picks.
    """
    picks: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=len(PICK_PAGES)) as executor:
        futures = {
            executor.submit(_fetch_pick, sport, url, edition_date): sport
            for sport, url in PICK_PAGES.items()
        }
        for future in as_completed(futures):
            try:
                pick = future.result()
            except (requests.RequestException, ValueError, TypeError):
                continue
            if pick is not None:
                picks.append(pick)
    if not picks:
        return None
    return max(picks, key=lambda pick: pick["expected_value_pct"])
