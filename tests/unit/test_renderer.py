# tests/unit/test_renderer.py
"""Unit tests for HTMLRenderer and render_from_file."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from src.models.edition import Edition, EditionMetadata, GenerationMetadata
from src.models.game import BettingLine, Game, GameStatus, TeamGameLine
from src.models.postseason import Postseason, PostseasonSeries
from src.models.story import Story, StoryType
from src.rendering.html_renderer import HTMLRenderer
from src.rendering.renderer import render_from_file
from tests.fixtures.builders import build_full_slate_edition


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------

TEMPLATES_DIR = Path(__file__).parents[2] / "templates"


def make_renderer() -> HTMLRenderer:
    return HTMLRenderer(templates_dir=TEMPLATES_DIR)


def make_minimal_edition(**overrides) -> Edition:
    """Return the smallest valid Edition that still renders successfully."""
    metadata = EditionMetadata(
        id="2026-07-13-0600",
        type="morning",
        date="2026-07-13",
        generated_at=datetime(2026, 7, 13, 6, 0, 0, tzinfo=timezone.utc),
        data_current_through=datetime(2026, 7, 13, 5, 55, 0, tzinfo=timezone.utc),
        timezone="America/New_York",
        status="published",
    )
    kwargs = dict(
        edition=metadata,
        lead_story=None,
        secondary_stories=[],
        games=[],
        standings=None,
        league_leaders=None,
        game_recaps=[],
        around_the_league=[],
        transactions=[],
        injuries=[],
        historical_items=[],
        generation_metadata=GenerationMetadata(pipeline_version="0.1.0"),
    )
    kwargs.update(overrides)
    return Edition(**kwargs)


# ---------------------------------------------------------------------------
# Test 1: Basic render
# ---------------------------------------------------------------------------


def test_basic_render_returns_html():
    edition = make_minimal_edition()
    renderer = make_renderer()
    result = renderer.render(edition)
    assert isinstance(result, str)
    assert len(result) > 0
    assert "<!doctype html>" in result.lower()
    assert '<link rel="preload" href="/static/fonts/Chomsky.woff2" as="font" type="font/woff2" crossorigin>' in result


def test_around_the_league_is_not_rendered():
    html = make_renderer().render(build_full_slate_edition())

    assert 'id="around-the-league"' not in html
    assert "Around the League" not in html


def test_standings_have_league_and_division_labels():
    html = make_renderer().render(build_full_slate_edition())

    assert "American League" in html
    assert "National League" in html
    for caption in ("AL East", "AL Central", "AL West", "NL East", "NL Central", "NL West"):
        assert caption in html


def test_standings_render_playoff_and_wild_card_tables_for_each_league():
    html = make_renderer().render(build_full_slate_edition())

    assert "AL Playoff Picture" in html
    assert "NL Playoff Picture" in html
    assert "AL Wildcard Hunt" in html
    assert "NL Wildcard Hunt" in html
    assert "Division leader" in html
    assert "Wild Card 1" in html


def test_postseason_section_renders_projected_field_before_games_begin():
    html = make_renderer().render(build_full_slate_edition())

    assert 'id="postseason"' in html
    assert "If the season ended today" in html
    assert "AL Playoff Field" in html
    assert "NL Playoff Field" in html


def test_postseason_series_card_shows_previous_game_score_then_series_score():
    previous_game = Game(
        game_id=9001,
        game_date="2026-09-29",
        status=GameStatus.final,
        away=TeamGameLine(team_id=1, team_abbr="BOS", team_name="Boston Red Sox", runs=2),
        home=TeamGameLine(team_id=2, team_abbr="NYY", team_name="New York Yankees", runs=4),
    )
    postseason = Postseason(
        games=[previous_game],
        series=[
            PostseasonSeries(
                key="AL Wild Card:1:2",
                round_name="AL Wild Card",
                league="AL",
                away_team="BOS",
                home_team="NYY",
                away_wins=0,
                home_wins=1,
                wins_required=2,
                status="NYY leads 1–0",
                previous_game_date="2026-09-29",
                previous_game_away_runs=2,
                previous_game_home_runs=4,
                games=[previous_game],
            )
        ],
    )

    html = make_renderer().render(make_minimal_edition(postseason=postseason))

    assert "Previous game · Sep 29" in html
    assert "<strong>BOS</strong><span>2</span>" in html
    assert "<strong>NYY</strong><span>4</span>" in html
    assert "NYY leads 1–0" in html


def test_standings_table_captions_have_contrasting_colors():
    css = (Path(__file__).parents[2] / "static/css/daily-sports-page.css").read_text()
    caption_rule = re.search(r"\.standings-table caption \{(?P<body>[^}]*)\}", css)

    assert caption_rule is not None
    assert "background: #111;" in caption_rule.group("body")
    assert "color: var(--color-bg);" in caption_rule.group("body")


def test_standings_tables_have_responsive_no_overlap_rules():
    css = (Path(__file__).parents[2] / "static/css/daily-sports-page.css").read_text()

    assert "@media screen and (min-width: 600px) and (max-width: 899px)" in css
    assert "grid-template-columns: minmax(0, 1fr);" in css
    assert "@media screen and (max-width: 599px)" in css
    assert ".standings-table .collapsible" in css
    assert "table-layout: fixed;" in css
    assert "overflow-wrap: anywhere;" in css


def test_pitching_leaders_include_strikeouts():
    html = make_renderer().render(build_full_slate_edition())

    assert 'data-category="k"' in html
    assert "SO Leaders" in html


def test_market_selector_lists_and_persists_local_editions():
    html = make_renderer().render(build_full_slate_edition())
    script = (Path(__file__).parents[2] / "static/js/daily-sports-page.js").read_text()

    assert 'data-market="philadelphia"' in html
    assert 'data-market-selector' in html
    assert '<option value="boston">Boston</option>' in html
    assert '<option value="new-york">New York</option>' in html
    assert '<option value="los-angeles">Los Angeles</option>' in html
    assert '<option value="chicago">Chicago</option>' in html
    assert '<option value="dallas">Dallas</option>' in html
    assert 'localStorage.setItem("tdsp-market", market)' in script
    assert '`/editions/${market}/${sportPath}`' in script
    assert 'window.location.pathname.includes("/ncaaf/")' in script
    assert 'window.location.pathname.includes("/nba/")' in script


def test_box_scores_follow_standings():
    html = make_renderer().render(build_full_slate_edition())

    assert html.index('id="standings"') < html.index('id="box-scores"')
    assert html.index('id="box-scores"') < html.index('id="league-leaders"')


def test_scoreboard_has_concise_today_schedule():
    html = make_renderer().render(build_full_slate_edition())
    scoreboard = html.split('id="scoreboard"', 1)[1].split("</section>", 1)[0]

    assert "Today's Schedule" in scoreboard
    assert "schedule-summary-table" in scoreboard
    assert "Teams" in scoreboard
    assert "Time" in scoreboard
    assert "Venue" in scoreboard
    assert "Pitcher" not in scoreboard.split("Today's Schedule", 1)[1]


def test_scoreboard_does_not_render_recap_links():
    html = make_renderer().render(build_full_slate_edition())
    scoreboard = html.split('id="scoreboard"', 1)[1].split("</section>", 1)[0]

    assert ">Recap<" not in scoreboard
    assert 'class="recap-cell"' not in scoreboard


def test_history_event_fragments_render_as_one_headline():
    html = make_renderer().render(build_full_slate_edition())
    first_history_item = html.split('class="history-item"', 1)[1].split("</li>", 1)[0]

    assert first_history_item.count('class="history-headline"') == 1
    assert 'class="history-description"' not in first_history_item


# ---------------------------------------------------------------------------
# Test 2: All section IDs present
# ---------------------------------------------------------------------------

EXPECTED_IDS = [
    'id="front-page"',
    'id="scoreboard"',
    'id="todays-games"',
    'id="standings"',
    'id="league-leaders"',
    'id="transactions"',
    'id="history"',
]


@pytest.mark.parametrize("section_id", EXPECTED_IDS)
def test_all_section_ids_present(section_id: str):
    edition = make_minimal_edition()
    renderer = make_renderer()
    html = renderer.render(edition)
    assert section_id in html, f"Missing section anchor: {section_id}"


# ---------------------------------------------------------------------------
# Test 3: Edition ID meta tag
# ---------------------------------------------------------------------------


def test_edition_id_meta_tag():
    edition = make_minimal_edition()
    renderer = make_renderer()
    html = renderer.render(edition)
    assert 'name="daily-sportz-page-edition-id"' in html
    assert "2026-07-13-0600" in html
    assert "Monday, July 13, 2026" in html


def test_production_urls_use_sportzpage_path():
    edition = make_minimal_edition()
    html = make_renderer().render(edition)
    assert 'href="https://thedailysportspage.com/subscriber/current/"' in html
    assert 'href="static/css/daily-sports-page.css?v=20261207-masthead-font"' in html
    assert 'src="static/js/daily-sports-page.js?v=20260930-postseason-score"' in html


def test_support_link_is_not_in_daily_edition_menu():
    html = make_renderer().render(make_minimal_edition())
    assert "buymeacoffee.com" not in html
    assert "Buy me a beer" not in html


def test_todays_games_renders_moneylines_and_run_total_only():
    game = Game(
        game_id=123,
        game_date="2026-07-13",
        status=GameStatus.scheduled,
        away=TeamGameLine(team_id=111, team_abbr="BOS", team_name="Boston Red Sox"),
        home=TeamGameLine(team_id=147, team_abbr="NYY", team_name="New York Yankees"),
        betting_line=BettingLine(
            away_moneyline=125,
            home_moneyline=-145,
            run_total=8.5,
            provider="DraftKings",
        ),
    )

    rendered = make_renderer().render(make_minimal_edition(games=[game]))

    assert "BOS</strong> +125" in rendered
    assert "NYY</strong> -145" in rendered
    assert "O/U</strong> 8.5" in rendered
    assert "Run Line" not in rendered
    assert "Over Odds" not in rendered


# ---------------------------------------------------------------------------
# Test 4: Masthead shows Eastern written time and Roman-numeral volume
# ---------------------------------------------------------------------------


def test_masthead_timestamps():
    edition = make_minimal_edition()
    renderer = make_renderer()
    html = renderer.render(edition)
    assert "Written at 2:00 AM EDT" in html
    assert "Morning Edition" in html
    assert "Volume CIII" in html
    assert "Generated at" not in html
    assert "Data current through" not in html


# ---------------------------------------------------------------------------
# Test 5: HTML escaping — XSS injection in team name
# ---------------------------------------------------------------------------


def test_html_escaping_team_name():
    xss_name = "<script>alert(1)</script>"
    away = TeamGameLine(
        team_id=1,
        team_abbr="XSS",
        team_name=xss_name,
        runs=None,
        hits=None,
        errors=None,
    )
    home = TeamGameLine(
        team_id=2,
        team_abbr="HOM",
        team_name="Home Team",
        runs=None,
        hits=None,
        errors=None,
    )
    game = Game(
        game_id=999,
        game_date="2026-07-13",
        status=GameStatus.scheduled,
        home=home,
        away=away,
    )
    edition = make_minimal_edition(games=[game])
    renderer = make_renderer()
    html = renderer.render(edition)
    assert "<script>alert" not in html
    assert "&lt;script&gt;" in html or "alert" not in html


# ---------------------------------------------------------------------------
# Test 6: Deterministic output
# ---------------------------------------------------------------------------


def test_render_is_deterministic():
    edition = make_minimal_edition()
    renderer = make_renderer()
    html1 = renderer.render(edition)
    html2 = renderer.render(edition)
    assert html1 == html2


# ---------------------------------------------------------------------------
# Test 7: Null sections render without exception
# ---------------------------------------------------------------------------


def test_null_sections_render_ok():
    edition = make_minimal_edition(
        standings=None,
        lead_story=None,
        league_leaders=None,
    )
    renderer = make_renderer()
    # Should not raise
    html = renderer.render(edition)
    assert "<!doctype html>" in html.lower()


# ---------------------------------------------------------------------------
# Test 8: render_from_file writes index.html and edition.json
# ---------------------------------------------------------------------------


def test_render_from_file(tmp_path: Path):
    edition = make_minimal_edition()
    edition_json = tmp_path / "edition.json"
    edition_json.write_text(edition.model_dump_json(), encoding="utf-8")

    output_dir = tmp_path / "output"
    result = render_from_file(edition_json, output_dir)

    assert result == output_dir / "index.html"
    assert (output_dir / "index.html").exists()
    assert (output_dir / "edition.json").exists()

    html = (output_dir / "index.html").read_text(encoding="utf-8")
    assert "<!doctype html>" in html.lower()

    reloaded = json.loads((output_dir / "edition.json").read_text())
    assert reloaded["edition"]["id"] == "2026-07-13-0600"


# ---------------------------------------------------------------------------
# Test: Lead story renders when present
# ---------------------------------------------------------------------------


def test_lead_story_renders():
    story = Story(
        headline="Yankees Win World Series",
        deck="New York defeats the Dodgers in Game 7.",
        byline="SportzBallz Staff",
        paragraphs=["It was a tense night at Yankee Stadium."],
        story_type=StoryType.lead,
    )
    edition = make_minimal_edition(lead_story=story)
    renderer = make_renderer()
    html = renderer.render(edition)
    assert "Yankees Win World Series" in html
    assert "Daily Sports Page Staff" in html
    assert "daily-sports-page.css?v=20261207-masthead-font" in html
