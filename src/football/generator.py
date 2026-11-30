from __future__ import annotations

import argparse
import asyncio
import json
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from jinja2 import Environment, FileSystemLoader, select_autoescape

from src.football.ai_recap import FootballLeadStoryService
from src.markets import DEFAULT_MARKET, MARKETS
from src.rendering.edition_meta import daypart_edition, format_eastern_time, volume_number

EASTERN = ZoneInfo("America/New_York")
SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
STANDINGS_URL = "https://site.web.api.espn.com/apis/v2/sports/football/nfl/standings"
NEWS_URL = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/news"
LEADERS_URL = "https://site.api.espn.com/apis/site/v3/sports/football/nfl/leaders"
FOOTBALL_HISTORY_PATH = Path(__file__).resolve().parents[2] / "data" / "history" / "football.json"
NFC_EAST = {"PHI", "DAL", "NYG", "WSH"}
LEADER_CATEGORIES = (
    "passingYards",
    "passingTouchdowns",
    "quarterbackRating",
    "rushingYards",
    "rushingTouchdowns",
    "receptions",
    "receivingYards",
    "receivingTouchdowns",
    "totalTouchdowns",
    "totalPoints",
)
LEADER_TAB_LABELS = {
    "passingYards": "Pass Yds",
    "passingTouchdowns": "Pass TD",
    "quarterbackRating": "QB Rating",
    "rushingYards": "Rush Yds",
    "rushingTouchdowns": "Rush TD",
    "receptions": "Rec",
    "receivingYards": "Rec Yds",
    "receivingTouchdowns": "Rec TD",
    "totalTouchdowns": "Total TD",
    "totalPoints": "Points",
}


def this_week_in_football(edition_date: date, limit: int = 5) -> dict[str, Any]:
    week_start = edition_date - timedelta(days=edition_date.weekday())
    week_dates = [week_start + timedelta(days=offset) for offset in range(7)]
    anniversary_dates = {(day.month, day.day): day for day in week_dates}
    payload = json.loads(FOOTBALL_HISTORY_PATH.read_text(encoding="utf-8"))
    candidates = []
    for event in payload["events"]:
        anniversary = anniversary_dates.get((event["month"], event["day"]))
        if not anniversary or event["year"] >= anniversary.year:
            continue
        text = event["description"].casefold()
        score = sum(
            weight
            for phrase, weight in (
                ("super bowl", 8),
                ("championship", 7),
                ("first", 5),
                ("record", 4),
                ("franchise", 3),
                ("touchdown", 2),
            )
            if phrase in text
        )
        candidates.append(
            {
                **event,
                "anniversary_date": anniversary,
                "anniversary_label": anniversary.strftime("%A, %B %-d"),
                "years_ago": anniversary.year - event["year"],
                "score": score,
            }
        )

    best_by_day: dict[date, dict[str, Any]] = {}
    for event in sorted(candidates, key=lambda item: (-item["score"], -item["year"])):
        best_by_day.setdefault(event["anniversary_date"], event)
    selected = list(best_by_day.values())
    if len(selected) < limit:
        selected_ids = {(event["date"], event["description"]) for event in selected}
        selected.extend(
            event
            for event in sorted(candidates, key=lambda item: (-item["score"], -item["year"]))
            if (event["date"], event["description"]) not in selected_ids
        )
    selected = sorted(
        selected[:limit],
        key=lambda item: (item["anniversary_date"], item["year"]),
    )
    for event in selected:
        event.pop("score", None)
    week_end = week_dates[-1]
    return {
        "label": f"{week_start.strftime('%B %-d')}–{week_end.strftime('%B %-d, %Y')}",
        "items": selected,
    }


def render_football_page(data: dict[str, Any], output_dir: Path) -> Path:
    env = Environment(
        loader=FileSystemLoader("templates"),
        autoescape=select_autoescape(["html", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.globals["cloudflare_web_analytics_token"] = os.getenv(
        "CLOUDFLARE_WEB_ANALYTICS_TOKEN", ""
    )
    env.globals["format_eastern_time"] = format_eastern_time
    env.globals["daypart_edition"] = daypart_edition
    env.globals["volume_number"] = volume_number
    env.globals["markets"] = MARKETS
    html = env.get_template("football.html.j2").render(page=data)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "edition.json").write_text(json.dumps(data, default=str, indent=2))
    path = output_dir / "index.html"
    path.write_text(html)
    return path


@dataclass
class FootballEditionGenerator:
    edition_date: date
    publication_date: date | None = None
    timeout: float = 20.0
    lead_story_service: FootballLeadStoryService | None = None

    def __post_init__(self) -> None:
        if self.lead_story_service is None and os.getenv("AI_PROVIDER") == "openai":
            self.lead_story_service = FootballLeadStoryService(timeout=self.timeout + 25)

    async def collect(self) -> dict[str, Any]:
        today = datetime.now(EASTERN).date()
        async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=True) as client:
            edition_scoreboard = await self._get(
                client, SCOREBOARD_URL, {"dates": self.edition_date.strftime("%Y%m%d")}
            )
            week = self._week_context(edition_scoreboard, self.edition_date)
            current_week, previous_week, next_week, standings, news, leaders = await asyncio.gather(
                self._get_week(client, week, week["number"]),
                self._get_week(client, week, week["number"] - 1 if week["number"] else None),
                self._get_week(client, week, week["number"] + 1 if week["number"] else None),
                self._get(client, STANDINGS_URL, {"region": "us", "lang": "en", "contentorigin": "espn", "type": "0", "level": "3"}),
                self._get(client, NEWS_URL, {"limit": "100"}),
                self._get_optional(client, LEADERS_URL, {}),
            )
        current_games = self._games(current_week)
        current_week_finished = bool(current_games) and all(
            game["completed"] for game in current_games
        )
        current_completed_games = [game for game in current_games if game["completed"]]
        previous_completed_games = [
            game for game in self._games(previous_week) if game["completed"]
        ]
        result_games = current_completed_games or previous_completed_games
        result_week_number = week["number"] if current_completed_games else (
            week["number"] - 1 if week["number"] else None
        )
        schedule_week_number = (
            week["number"] + 1 if current_week_finished and week["number"] else week["number"]
        )
        scheduled_games = [
            game for game in (self._games(next_week) if current_week_finished else current_games)
            if not game["completed"]
        ]
        for game in scheduled_games:
            game["is_today"] = game["date"] == today.isoformat()
        lead_game = self._select_lead_game(result_games)
        lead = self._lead_story(lead_game) if lead_game else None
        if lead_game and self.lead_story_service:
            generated = await self.lead_story_service.generate(
                lead_game, self.edition_date.isoformat()
            )
            if not generated:
                for headline_article in self._news_candidates(news):
                    generated = await self.lead_story_service.generate_from_news(
                        headline_article, self.edition_date.isoformat()
                    )
                    if generated:
                        break
            lead = generated or lead
        elif self.lead_story_service:
            for headline_article in self._news_candidates(news):
                lead = await self.lead_story_service.generate_from_news(
                    headline_article, self.edition_date.isoformat()
                )
                if lead:
                    break
        return {
            "generated_at": datetime.now(EASTERN),
            "edition_date": self.publication_date or self.edition_date,
            "coverage_date": self.edition_date,
            "season_label": week["season_label"],
            "week_label": self._week_label(week, schedule_week_number),
            "week_detail": self._week_detail(week, schedule_week_number),
            "scoreboard_week_label": self._week_label(week, result_week_number),
            "box_scores_week_label": self._week_label(week, result_week_number),
            "market_slug": DEFAULT_MARKET.slug,
            "market_label": DEFAULT_MARKET.label,
            "market_teams": list(DEFAULT_MARKET.football_teams),
            "canonical_path": "/football/",
            "lead": lead,
            "scoreboard": result_games,
            "box_scores": result_games,
            "schedule": scheduled_games,
            "standings": self._standings(standings),
            "league_leaders": self._league_leaders(leaders),
            "leaders_season_label": self._leaders_season_label(leaders),
            "this_week_in_football": this_week_in_football(
                self.publication_date or self.edition_date
            ),
        }

    async def _get(self, client: httpx.AsyncClient, url: str, params: dict[str, str]) -> dict[str, Any]:
        response = await client.get(
            url,
            params=params,
            headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
                "Accept": "application/json,text/plain,*/*",
            },
        )
        response.raise_for_status()
        return response.json()

    async def _get_optional(
        self, client: httpx.AsyncClient, url: str, params: dict[str, str]
    ) -> dict[str, Any]:
        try:
            return await self._get(client, url, params)
        except (httpx.HTTPError, ValueError):
            return {}

    async def _get_week(
        self, client: httpx.AsyncClient, context: dict[str, Any], number: int | None
    ) -> dict[str, Any]:
        if not number or number < 1 or not context["season_type"]:
            return {}
        payload = await self._get_optional(
            client,
            SCOREBOARD_URL,
            {
                "dates": str(context["season_year"]),
                "seasontype": str(context["season_type"]),
                "week": str(number),
                "limit": "100",
            },
        )
        league = (payload.get("leagues") or [{}])[0]
        season = league.get("season") or {}
        season_type = season.get("type") or {}
        if (
            str(season.get("year")) != str(context["season_year"])
            or str(season_type.get("id")) != str(context["season_type"])
            or str((payload.get("week") or {}).get("number")) != str(number)
        ):
            return {}
        return payload

    @staticmethod
    def _games(payload: dict[str, Any]) -> list[dict[str, Any]]:
        games: list[dict[str, Any]] = []
        for event in payload.get("events", []):
            competition = (event.get("competitions") or [{}])[0]
            competitors = competition.get("competitors") or []
            by_side = {c.get("homeAway"): c for c in competitors}
            away, home = by_side.get("away", {}), by_side.get("home", {})
            status = (competition.get("status") or event.get("status") or {}).get("type", {})
            venue = (competition.get("venue") or {}).get("fullName", "Venue TBA")
            start = event.get("date")
            start_et = datetime.fromisoformat(start.replace("Z", "+00:00")).astimezone(EASTERN) if start else None
            odds = (competition.get("odds") or [{}])[0]
            away_team = FootballEditionGenerator._team(away)
            home_team = FootballEditionGenerator._team(home)
            team_abbr_by_id = {
                str((competitor.get("team") or {}).get("id")): (
                    competitor.get("team") or {}
                ).get("abbreviation", "")
                for competitor in competitors
                if (competitor.get("team") or {}).get("id") is not None
            }
            period_count = max(
                len(away_team["line_scores"]), len(home_team["line_scores"]), 4
            )
            away_team["line_scores"].extend(
                ["—"] * (period_count - len(away_team["line_scores"]))
            )
            home_team["line_scores"].extend(
                ["—"] * (period_count - len(home_team["line_scores"]))
            )
            games.append({
                "id": str(event.get("id", "")),
                "name": event.get("name", "NFL game"),
                "away": away_team,
                "home": home_team,
                "period_labels": FootballEditionGenerator._period_labels(period_count),
                "game_leaders": FootballEditionGenerator._game_leaders(
                    competition, team_abbr_by_id
                ),
                "status": status.get("description", "Scheduled"),
                "completed": bool(status.get("completed")),
                "detail": status.get("shortDetail") or status.get("detail") or "",
                "date": start_et.date().isoformat() if start_et else "",
                "date_label": start_et.strftime("%a, %b %-d") if start_et else "Date TBA",
                "time": start_et.strftime("%-I:%M %p ET") if start_et else "TBA",
                "venue": venue,
                "broadcast": ", ".join(competition.get("broadcasts", [{}])[0].get("names", [])) if competition.get("broadcasts") else "",
                "odds": odds.get("details") or odds.get("spread") or "",
                "over_under": odds.get("overUnder"),
            })
        return games

    @staticmethod
    def _week_context(
        payload: dict[str, Any], target_date: date | None = None
    ) -> dict[str, Any]:
        league = (payload.get("leagues") or [{}])[0]
        season = league.get("season") or {}
        season_type = season.get("type") or {}
        raw_number = (payload.get("week") or {}).get("number")
        number = int(raw_number) if str(raw_number).isdigit() else None
        label = f"Week {number}" if number else "NFL Schedule"
        detail = ""
        entries = []
        for period in league.get("calendar") or []:
            if str(period.get("value")) != str(season_type.get("id")):
                continue
            entries = period.get("entries") or []
            if number is None and target_date:
                target = datetime.combine(target_date, datetime.min.time(), EASTERN)
                target += timedelta(hours=12)
                for entry in entries:
                    if not entry.get("startDate") or not entry.get("endDate"):
                        continue
                    starts = datetime.fromisoformat(entry["startDate"].replace("Z", "+00:00"))
                    ends = datetime.fromisoformat(entry["endDate"].replace("Z", "+00:00"))
                    if starts <= target.astimezone(starts.tzinfo) <= ends:
                        number = int(entry["value"])
                        break
            for entry in entries:
                if str(entry.get("value")) == str(number):
                    label = entry.get("label") or label
                    detail = entry.get("detail") or ""
                    break
        return {
            "season_year": season.get("year") or datetime.now(EASTERN).year,
            "season_type": season_type.get("id"),
            "season_label": season_type.get("name", "NFL"),
            "number": number,
            "label": label,
            "detail": detail,
            "entries": entries,
        }

    @staticmethod
    def _week_label(context: dict[str, Any], number: int | None) -> str:
        if not number or number < 1:
            return "Previous Week"
        entry = next(
            (item for item in context.get("entries", []) if str(item.get("value")) == str(number)),
            None,
        )
        return str((entry or {}).get("label") or f"Week {number}")

    @staticmethod
    def _week_detail(context: dict[str, Any], number: int | None) -> str:
        entry = next(
            (item for item in context.get("entries", []) if str(item.get("value")) == str(number)),
            None,
        )
        return str((entry or {}).get("detail") or "")

    @staticmethod
    def _team(competitor: dict[str, Any]) -> dict[str, Any]:
        team = competitor.get("team") or {}
        return {
            "abbr": team.get("abbreviation", "TBA"),
            "name": team.get("displayName", team.get("name", "TBA")),
            "score": competitor.get("score", "0"),
            "record": ((competitor.get("records") or [{}])[0]).get("summary", ""),
            "winner": competitor.get("winner", False),
            "line_scores": [
                str(line.get("displayValue", line.get("value", "—")))
                for line in competitor.get("linescores") or []
            ],
        }

    @staticmethod
    def _period_labels(period_count: int) -> list[str]:
        labels = ["1", "2", "3", "4"]
        if period_count > 4:
            labels.extend(
                "OT" if overtime == 1 else f"{overtime}OT"
                for overtime in range(1, period_count - 3)
            )
        return labels[:period_count]

    @staticmethod
    def _game_leaders(
        competition: dict[str, Any], team_abbr_by_id: dict[str, str]
    ) -> list[dict[str, str]]:
        labels = {
            "passingYards": "Passing",
            "rushingYards": "Rushing",
            "receivingYards": "Receiving",
        }
        leaders: list[dict[str, str]] = []
        categories = {
            category.get("name"): category
            for category in competition.get("leaders") or []
        }
        for category_name, label in labels.items():
            leader = ((categories.get(category_name) or {}).get("leaders") or [{}])[0]
            athlete = leader.get("athlete") or {}
            if not athlete.get("displayName") or not leader.get("displayValue"):
                continue
            team_id = str((leader.get("team") or athlete.get("team") or {}).get("id", ""))
            leaders.append({
                "category": category_name,
                "label": label,
                "name": str(athlete["displayName"]),
                "position": str((athlete.get("position") or {}).get("abbreviation", "")),
                "team": str(team_abbr_by_id.get(team_id, "")),
                "value": str(leader["displayValue"]),
            })
        return leaders

    @staticmethod
    def _select_lead(games: list[dict[str, Any]]) -> dict[str, Any] | None:
        game = FootballEditionGenerator._select_lead_game(games)
        return FootballEditionGenerator._lead_story(game) if game else None

    @staticmethod
    def _select_lead_game(games: list[dict[str, Any]]) -> dict[str, Any] | None:
        completed = [game for game in games if game["completed"]]
        for teams in ({"PHI"}, NFC_EAST):
            match = next((game for game in completed if {game["away"]["abbr"], game["home"]["abbr"]} & teams), None)
            if match:
                return match
        return completed[0] if completed else None

    @staticmethod
    def _lead_story(
        game: dict[str, Any], market_label: str = "Philadelphia"
    ) -> dict[str, Any]:
        away, home = game["away"], game["home"]
        winner = away if away["winner"] else home
        loser = home if winner is away else away
        return {
            "headline": f"{winner['name']} Take the Day, {winner['score']}-{loser['score']}",
            "deck": f"{winner['abbr']} finished ahead of {loser['abbr']} in {game['status'].lower()} action at {game['venue']}.",
            "paragraphs": [
                f"The {winner['name']} came away with a {winner['score']}-{loser['score']} result over the {loser['name']}, putting the defining score of the day at the top of The Daily Sports Page's football edition.",
                f"The game was played at {game['venue']}. The result offers an early checkpoint for both clubs as the NFL calendar moves toward the regular season.",
                f"The {market_label} edition follows its local clubs first while keeping the full NFL slate in view.",
            ],
            "ai_generated": False,
            "espn_game_id": str(game["id"]),
            "edition_date": "",
        }

    @staticmethod
    def _standings(payload: dict[str, Any]) -> list[dict[str, Any]]:
        groups: list[dict[str, Any]] = []
        root = (payload.get("children") or [])
        for conference in root:
            for division in conference.get("children", []):
                rows = []
                for entry in ((division.get("standings") or {}).get("entries") or []):
                    stats = {s.get("name"): s.get("displayValue") for s in entry.get("stats", [])}
                    team = entry.get("team") or {}
                    rows.append({
                        "abbr": team.get("abbreviation", ""),
                        "name": team.get("displayName", ""),
                        "wins": stats.get("wins", "0"),
                        "losses": stats.get("losses", "0"),
                        "ties": stats.get("ties", "0"),
                        "pct": stats.get("winPercent", ".000"),
                        "diff": stats.get("pointDifferential", "0"),
                    })
                if rows:
                    groups.append({"name": division.get("name", "Division"), "rows": rows})
        return groups

    @staticmethod
    def _news(payload: dict[str, Any]) -> list[dict[str, str]]:
        stories = []
        for article in payload.get("articles", []):
            api_url = ((article.get("links") or {}).get("api", {}).get("self") or {}).get(
                "href", ""
            )
            if (
                article.get("type") == "Media"
                or article.get("premium") is True
                or not article.get("id")
                or not api_url.startswith("https://content.core.api.espn.com/")
            ):
                continue
            stories.append({
                "id": str(article["id"]),
                "headline": article.get("headline", "NFL notebook"),
                "description": article.get("description", ""),
                "api_url": api_url,
            })
        return stories[:8]

    @staticmethod
    def _select_news_lead(payload: dict[str, Any]) -> dict[str, str] | None:
        return next(iter(FootballEditionGenerator._news_candidates(payload)), None)

    @staticmethod
    def _news_candidates(payload: dict[str, Any]) -> list[dict[str, str]]:
        candidates = []
        for article in payload.get("articles", []):
            api_url = ((article.get("links") or {}).get("api", {}).get("self") or {}).get(
                "href", ""
            )
            if (
                article.get("type") == "Media"
                or article.get("premium") is True
                or not article.get("id")
                or not article.get("headline")
                or not api_url.startswith("https://content.core.api.espn.com/")
            ):
                continue
            candidates.append({
                "id": str(article["id"]),
                "headline": str(article["headline"]),
                "description": str(article.get("description") or ""),
                "api_url": api_url,
            })
        return candidates

    @staticmethod
    def _league_leaders(payload: dict[str, Any]) -> list[dict[str, Any]]:
        categories = {
            category.get("name"): category
            for category in (payload.get("leaders") or {}).get("categories", [])
        }
        result: list[dict[str, Any]] = []
        for category_name in LEADER_CATEGORIES:
            category = categories.get(category_name)
            if not category:
                continue
            rows = []
            seen_athletes: set[str] = set()
            for leader in category.get("leaders") or []:
                athlete = leader.get("athlete") or {}
                team = leader.get("team") or {}
                if not athlete.get("displayName"):
                    continue
                athlete_key = str(athlete.get("id") or athlete["displayName"]).casefold()
                if athlete_key in seen_athletes:
                    continue
                seen_athletes.add(athlete_key)
                rows.append(
                    {
                        "rank": len(rows) + 1,
                        "name": athlete["displayName"],
                        "position": (athlete.get("position") or {}).get("abbreviation", ""),
                        "team": team.get("abbreviation", ""),
                        "value": leader.get("displayValue", ""),
                    }
                )
                if len(rows) == 5:
                    break
            if rows:
                result.append(
                    {
                        "name": category_name,
                        "tab_label": LEADER_TAB_LABELS[category_name],
                        "label": category.get("displayName", category_name),
                        "abbreviation": category.get("abbreviation", ""),
                        "rows": rows,
                    }
                )
        return result

    @staticmethod
    def _leaders_season_label(payload: dict[str, Any]) -> str:
        season = payload.get("requestedSeason") or payload.get("currentSeason") or {}
        season_type = season.get("type") or {}
        return " ".join(
            part
            for part in (str(season.get("year") or ""), season_type.get("name", ""))
            if part
        )

    async def generate(self, output_dir: Path) -> Path:
        data = await self.collect()
        return render_football_page(data, output_dir)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", type=date.fromisoformat, default=date.today() - timedelta(days=1))
    parser.add_argument("--publication-date", type=date.fromisoformat)
    parser.add_argument("--build-dir", type=Path, default=Path("build/football"))
    args = parser.parse_args()
    path = asyncio.run(
        FootballEditionGenerator(
            args.date, publication_date=args.publication_date
        ).generate(args.build_dir)
    )
    print(f"Football edition rendered to {path}")


if __name__ == "__main__":
    main()
