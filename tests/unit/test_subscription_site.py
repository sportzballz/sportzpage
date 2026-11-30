from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path

from scripts.assemble_subscription_site import assemble


def _write_edition(directory: Path, day: str, marker: str = "full-story-marker") -> None:
    directory.mkdir(parents=True, exist_ok=True)
    payload = {
        "edition": {"id": f"{day}-morning", "date": day},
        "lead_story": {
            "headline": f"Headline for {day}",
            "deck": "A concise public preview.",
            "paragraphs": [marker],
        },
    }
    (directory / "edition.json").write_text(json.dumps(payload), encoding="utf-8")
    (directory / "index.html").write_text(
        f'<html><head><link rel="canonical" href="https://thedailysportspage.com/"></head>'
        f"<body>{marker}</body></html>",
        encoding="utf-8",
    )


def _write_football_edition(
    directory: Path, day: str, marker: str = "football-full-marker"
) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    payload = {
        "edition_date": day,
        "generated_at": f"{day}T08:00:00-04:00",
        "lead": {
            "headline": f"NFL headline for {day}",
            "deck": "Football is the offseason lead.",
            "paragraphs": [marker],
        },
    }
    (directory / "edition.json").write_text(json.dumps(payload), encoding="utf-8")
    (directory / "index.html").write_text(
        '<html><body><nav class="sport-tabs">'
        '<a class="sport-tab" href="/subscriber/current/">MLB</a>'
        '<a class="sport-tab is-active" href="/subscriber/current/football/">NFL</a>'
        f"</nav>{marker}</body></html>",
        encoding="utf-8",
    )


def test_offseason_excludes_mlb_and_uses_nfl_as_the_landing_edition(tmp_path: Path) -> None:
    build = tmp_path / "build"
    football = tmp_path / "football"
    static = tmp_path / "static"
    _write_football_edition(football, "2026-10-30")
    static.mkdir()

    previous = tmp_path / "previous"
    _write_edition(previous / "archive/2026-10-29", "2026-10-29", "saved-mlb-archive")

    output = tmp_path / "dist"
    assemble(
        build,
        football,
        static,
        previous,
        output,
        include_mlb=False,
    )

    landing = (output / "index.html").read_text(encoding="utf-8")
    current = (output / "subscriber/current/index.html").read_text(encoding="utf-8")
    football_html = (output / "subscriber/current/football/index.html").read_text(
        encoding="utf-8"
    )
    delivery = json.loads((output / "delivery/current/manifest.json").read_text())

    assert "NFL headline for 2026-10-30" in landing
    assert "plus MLB in season" in landing
    assert "/subscriber/current/football/" in current
    assert not (output / "subscriber/current/edition.json").exists()
    assert "MLB</a>" not in football_html
    assert "football-full-marker" in football_html
    assert delivery["edition_url"].endswith("/subscriber/current/football/")
    assert "saved-mlb-archive" in (output / "archive/2026-10-29/index.html").read_text()
    for market in (
        "philadelphia",
        "boston",
        "new-york",
        "los-angeles",
        "chicago",
        "dallas",
    ):
        market_root = (output / "editions" / market / "index.html").read_text()
        market_football = (output / "editions" / market / "football/index.html").read_text()
        assert f"/editions/{market}/football/" in market_root
        assert "MLB</a>" not in market_football


def test_offseason_archives_the_previous_nfl_led_edition(tmp_path: Path) -> None:
    build = tmp_path / "build"
    football = tmp_path / "football"
    static = tmp_path / "static"
    _write_football_edition(football, "2026-11-06", "current-football")
    static.mkdir()

    previous = tmp_path / "previous"
    previous_current = previous / "subscriber/current"
    _write_football_edition(
        previous_current / "football", "2026-11-05", "archived-football"
    )
    previous_current.mkdir(parents=True, exist_ok=True)
    (previous_current / "index.html").write_text(
        '<meta http-equiv="refresh" content="0;url=/subscriber/current/football/">',
        encoding="utf-8",
    )

    output = tmp_path / "dist"
    assemble(build, football, static, previous, output, include_mlb=False)

    archived = output / "archive/2026-11-05"
    assert "url=football/" in (archived / "index.html").read_text()
    assert "archived-football" in (archived / "football/index.html").read_text()
    assert archived.exists()
    manifest = json.loads((output / "archive/manifest.json").read_text())
    assert "2026-11-05" not in manifest["editions"]


def test_archive_index_only_lists_the_public_sample_window(tmp_path: Path) -> None:
    build = tmp_path / "build"
    football = tmp_path / "football"
    static = tmp_path / "static"
    _write_football_edition(football, "2026-11-06")
    static.mkdir()
    previous = tmp_path / "previous"
    for day in ("2026-11-05", "2026-11-04", "2026-11-03", "2026-11-02", "2026-11-01", "2026-10-31", "2026-10-28"):
        _write_edition(previous / "archive" / day, day)

    output = tmp_path / "dist"
    assemble(build, football, static, previous, output, include_mlb=False)

    archive_index = (output / "archive/index.html").read_text()
    manifest = json.loads((output / "archive/manifest.json").read_text())
    assert manifest["editions"] == [
        "2026-11-03",
        "2026-11-02",
        "2026-11-01",
        "2026-10-31",
    ]
    assert "/archive/2026-11-03/" in archive_index
    assert "/archive/2026-11-05/" not in archive_index
    assert "/archive/2026-10-28/" not in archive_index
    assert not (output / "archive/2026-10-28").exists()


def test_missing_public_sample_route_redirects_instead_of_access_denied(
    tmp_path: Path,
) -> None:
    build = tmp_path / "build"
    football = tmp_path / "football"
    static = tmp_path / "static"
    _write_football_edition(football, "2026-11-06")
    static.mkdir()

    output = tmp_path / "dist"
    assemble(build, football, static, tmp_path / "previous", output, include_mlb=False)

    for day in ("2026-11-03", "2026-11-02", "2026-11-01", "2026-10-31"):
        fallback = (output / "archive" / day / "index.html").read_text()
        assert 'content="0;url=/"' in fallback
    assert json.loads((output / "archive/manifest.json").read_text())["editions"] == []


def test_assembles_honor_supported_homepage_current_and_delivery(tmp_path: Path) -> None:
    build = tmp_path / "build"
    football = tmp_path / "football"
    static = tmp_path / "static"
    _write_edition(build, "2026-08-21")
    _write_edition(football, "2026-08-21", "football-full-marker")
    (static / "css").mkdir(parents=True)
    (static / "css" / "daily-sports-page.css").write_text("body{}", encoding="utf-8")

    output = tmp_path / "dist"
    assemble(build, football, static, tmp_path / "previous", output)

    landing = (output / "index.html").read_text(encoding="utf-8")
    assert "Headline for 2026-08-21" in landing
    assert "Today’s edition &bull; August 21, 2026" in landing
    assert "A concise public preview." not in landing
    assert "full-story-marker" not in landing
    assert "Today’s complete edition is available in The Daily Sports Page app" in landing
    assert "Last Week in Sports" in landing
    assert landing.index("Last Week in Sports") < landing.index("Letter to the Editor")
    assert "Previous seven editions" not in landing
    assert "One-time or monthly tips through Buy Me a Coffee" not in landing
    assert "Buy me a beer 🍻" not in landing
    assert "https://buymeacoffee.com/thedailysportspage" not in landing
    assert "https://apps.apple.com/app/id6808274175" in landing
    assert "Get today’s complete edition on the App Store" in landing
    assert "<h2>Headline for 2026-08-21</h2>" in landing
    assert "app-store-headline" not in landing
    assert 'href="/subscriber/current/"' not in landing
    assert "Help shape the next edition" in landing
    assert "Letter to the Editor" in landing
    assert "Reader feedback" not in landing
    assert 'data-feedback-form' in landing
    assert "fetch('/api/feedback'" in landing
    assert 'maxlength="3000"' in landing
    landing_text = re.sub(r"<[^>]+>", " ", landing).lower()
    assert "free" not in landing_text
    assert "subscribe" not in landing_text
    assert 'subscription.css?v=20260908-app-store-sample' in landing
    assert "full-story-marker" in (output / "subscriber/current/index.html").read_text()
    assert "football-full-marker" in (output / "subscriber/current/football/index.html").read_text()
    assert "Read the complete edition" in (output / "delivery/current/email.html").read_text()
    delivery = json.loads((output / "delivery/current/manifest.json").read_text())
    assert delivery["edition_url"].endswith("/subscriber/current/")
    assert set(delivery["formats"]) == {"digest_html", "full_html", "print_html"}
    assert json.loads((output / "archive/manifest.json").read_text()) == {"editions": []}
    current_html = (output / "subscriber/current/index.html").read_text()
    assert 'rel="canonical" href="https://thedailysportspage.com/subscriber/current/"' in current_html
    assert '"@type":"NewsArticle"' in current_html
    assert current_html.count('property="og:type"') == 1
    assert "Headline for 2026-08-21 — The Daily Sports Page" in current_html
    assert "Sitemap: https://thedailysportspage.com/sitemap.xml" in (output / "robots.txt").read_text()
    assert "https://thedailysportspage.com/subscriber/current/" in (output / "sitemap.xml").read_text()
    privacy = (output / "privacy/index.html").read_text()
    assert 'rel="canonical" href="https://thedailysportspage.com/privacy/"' in privacy
    assert "Cloudflare Web Analytics" in privacy
    assert "Reader feedback is retained for up to 180 days" in privacy
    assert "does not transmit it to The Daily Sports Page" in privacy
    assert 'href="/privacy/">Privacy Policy</a>' in landing
    assert "https://thedailysportspage.com/privacy/" in (output / "sitemap.xml").read_text()
    assert "localStorage.getItem('tdsp-market')" not in landing
    for market in (
        "philadelphia",
        "boston",
        "new-york",
        "los-angeles",
        "chicago",
        "dallas",
    ):
        assert (output / "editions" / market / "index.html").exists()
        assert (output / "editions" / market / "football/index.html").exists()
        assert f"https://thedailysportspage.com/editions/{market}/" in (
            output / "sitemap.xml"
        ).read_text()


def test_promotes_previous_current_and_keeps_seven_editions(tmp_path: Path) -> None:
    build = tmp_path / "build"
    football = tmp_path / "football"
    static = tmp_path / "static"
    _write_edition(build, "2026-08-21")
    _write_edition(football, "2026-08-21")
    static.mkdir()

    previous = tmp_path / "previous"
    _write_edition(previous / "subscriber/current", "2026-08-20", "yesterday-full")
    previous_index = previous / "subscriber/current/index.html"
    previous_index.write_text(
        previous_index.read_text().replace(
            "</body>",
            '<ul><li class="support-item">'
            '<a href="https://buymeacoffee.com/thedailysportspage">'
            "Buy me a beer 🍻</a></li></ul></body>",
        )
    )
    for offset in range(2, 10):
        day = (date(2026, 8, 21) - timedelta(days=offset)).isoformat()
        _write_edition(previous / "archive" / day, day)
    _write_edition(previous / "archive/2026-08-21", "2026-08-21", "current-must-stay-paid")

    output = tmp_path / "dist"
    assemble(build, football, static, previous, output)

    manifest = json.loads((output / "archive/manifest.json").read_text())["editions"]
    assert manifest == [
        "2026-08-18",
        "2026-08-17",
        "2026-08-16",
        "2026-08-15",
    ]
    assert "yesterday-full" in (output / "archive/2026-08-20/index.html").read_text()
    assert not (output / "archive/2026-08-13").exists()
    assert not (output / "archive/2026-08-21").exists()
    landing = (output / "index.html").read_text()
    assert "/archive/2026-08-20/" not in landing
    assert "/archive/2026-08-19/" not in landing
    assert 'href="/archive/2026-08-18/"' in landing
    assert 'href="/archive/2026-08-17/"' in landing
    assert 'href="/archive/2026-08-16/"' in landing
    assert 'href="/archive/2026-08-15/"' in landing
    assert 'href="/archive/2026-08-14/"' not in landing
    archived_html = (output / "archive/2026-08-20/index.html").read_text()
    assert "buymeacoffee.com" not in archived_html
    assert "Buy me a beer" not in archived_html
    assert 'rel="canonical" href="https://thedailysportspage.com/archive/2026-08-20/"' in archived_html
    assert 'property="og:type" content="article"' in archived_html
    sitemap = (output / "sitemap.xml").read_text()
    assert "https://thedailysportspage.com/archive/2026-08-20/" not in sitemap
    assert "https://thedailysportspage.com/archive/2026-08-18/" in sitemap
    assert "https://thedailysportspage.com/support/" not in sitemap
    assert "https://thedailysportspage.com/subscribe/" not in sitemap


def test_accepts_legacy_dated_archive_without_edition_json(tmp_path: Path) -> None:
    build = tmp_path / "build"
    football = tmp_path / "football"
    static = tmp_path / "static"
    _write_edition(build, "2026-08-21")
    _write_edition(football, "2026-08-21")
    static.mkdir()
    legacy = tmp_path / "previous/archive/2026-08-20"
    legacy.mkdir(parents=True)
    (legacy / "index.html").write_text("legacy newspaper", encoding="utf-8")

    output = tmp_path / "dist"
    assemble(build, football, static, tmp_path / "previous", output)

    assert json.loads((output / "archive/manifest.json").read_text())["editions"] == []
    assert (output / "archive/2026-08-20/index.html").read_text() == "legacy newspaper"


def test_cloudfront_function_routes_football_to_current_edition() -> None:
    code = Path("terraform/functions/directory-index.js").read_text(encoding="utf-8")
    assert "uri === '/football'" in code
    assert "location: { value: '/subscriber/current/football/' }" in code
    assert "uri.startsWith('/subscriber/')" not in code
    assert "uri.startsWith('/delivery/')" not in code
    assert "request.uri = '/static/icons/favicon.ico'" in code


def test_cloudfront_function_routes_ncaaf_to_current_edition() -> None:
    code = Path("terraform/functions/directory-index.js").read_text(encoding="utf-8")
    assert "uri === '/ncaaf'" in code
    assert "location: { value: '/subscriber/current/ncaaf/' }" in code


def test_assembles_ncaaf_current_and_market_routes(tmp_path: Path) -> None:
    build = tmp_path / "build"
    football = tmp_path / "football"
    ncaaf = tmp_path / "ncaaf"
    static = tmp_path / "static"
    _write_edition(build, "2026-09-10")
    _write_edition(football, "2026-09-10")
    _write_edition(ncaaf, "2026-09-10", "ncaaf-marker")
    static.mkdir()

    output = tmp_path / "dist"
    assemble(
        build,
        football,
        static,
        tmp_path / "previous",
        output,
        ncaaf_dir=ncaaf,
    )

    assert "ncaaf-marker" in (output / "subscriber/current/ncaaf/index.html").read_text()
    assert (output / "editions/philadelphia/ncaaf/index.html").exists()
    assert "https://thedailysportspage.com/ncaaf/" in (output / "sitemap.xml").read_text()


def test_assembles_nhl_current_and_market_routes(tmp_path: Path) -> None:
    build = tmp_path / "build"
    football = tmp_path / "football"
    static = tmp_path / "static"
    nhl_markets = tmp_path / "nhl-markets"
    _write_edition(build, "2026-09-15")
    _write_edition(football, "2026-09-15")
    static.mkdir()
    for market in ("philadelphia", "boston", "new-york", "los-angeles", "chicago", "dallas"):
        _write_edition(nhl_markets / market, "2026-09-15", f"nhl-{market}")
    output = tmp_path / "dist"
    assemble(build, football, static, tmp_path / "previous", output, nhl_market_dir=nhl_markets)
    assert "nhl-philadelphia" in (output / "subscriber/current/nhl/index.html").read_text()
    assert "nhl-philadelphia" in (output / "nhl/index.html").read_text()
    assert "nhl-boston" in (output / "editions/boston/nhl/index.html").read_text()
    assert "https://thedailysportspage.com/nhl/" in (output / "sitemap.xml").read_text()


def test_assembles_nba_current_and_market_routes(tmp_path: Path) -> None:
    build = tmp_path / "build"
    football = tmp_path / "football"
    static = tmp_path / "static"
    nba_markets = tmp_path / "nba-markets"
    _write_edition(build, "2026-10-11")
    _write_edition(football, "2026-10-11")
    static.mkdir()
    for market in ("philadelphia", "boston", "new-york", "los-angeles", "chicago", "dallas"):
        _write_edition(nba_markets / market, "2026-10-11", f"nba-{market}")

    output = tmp_path / "dist"
    assemble(build, football, static, tmp_path / "previous", output, nba_market_dir=nba_markets)
    assert "nba-philadelphia" in (output / "subscriber/current/nba/index.html").read_text()
    assert "nba-philadelphia" in (output / "nba/index.html").read_text()
    assert "nba-boston" in (output / "editions/boston/nba/index.html").read_text()
    assert "https://thedailysportspage.com/nba/" in (output / "sitemap.xml").read_text()


def test_cloudfront_function_routes_nba_to_current_edition() -> None:
    code = Path("terraform/functions/directory-index.js").read_text()
    assert "uri === '/nba'" in code
    assert "location: { value: '/subscriber/current/nba/' }" in code


def test_cloudfront_function_routes_mens_hoops_to_current_edition() -> None:
    code = Path("terraform/functions/directory-index.js").read_text()
    assert "uri === '/mens-hoops'" in code
    assert "location: { value: '/subscriber/current/mens-hoops/' }" in code


def test_assembles_daily_puzzle_page(tmp_path: Path) -> None:
    build = tmp_path / "baseball"
    football = tmp_path / "football"
    puzzles = tmp_path / "puzzles"
    static = tmp_path / "static"
    _write_edition(build, "2026-11-30")
    _write_football_edition(football, "2026-11-30")
    _write_football_edition(puzzles, "2026-11-30", "daily-puzzle-marker")
    static.mkdir()

    output = tmp_path / "dist"
    assemble(
        build,
        football,
        static,
        tmp_path / "previous",
        output,
        puzzles_dir=puzzles,
    )

    assert "daily-puzzle-marker" in (
        output / "subscriber/current/puzzles/index.html"
    ).read_text()
    assert "/subscriber/current/puzzles/" in (output / "puzzles/index.html").read_text()
    assert "https://thedailysportspage.com/puzzles/" in (
        output / "sitemap.xml"
    ).read_text()


def test_assembles_mens_hoops_current_and_market_routes(tmp_path: Path) -> None:
    build = tmp_path / "baseball"
    football = tmp_path / "football"
    static = tmp_path / "static"
    hoops_markets = tmp_path / "mens-hoops-markets"
    _write_edition(build, "2026-11-02", "baseball-marker")
    _write_edition(football, "2026-11-02", "football-marker")
    static.mkdir()
    for market in ("philadelphia", "boston", "new-york", "los-angeles", "chicago", "dallas"):
        _write_edition(hoops_markets / market, "2026-11-02", f"hoops-{market}")

    output = tmp_path / "dist"
    assemble(
        build,
        football,
        static,
        tmp_path / "previous",
        output,
        mens_hoops_market_dir=hoops_markets,
    )
    assert "hoops-philadelphia" in (output / "subscriber/current/mens-hoops/index.html").read_text()
    assert "hoops-philadelphia" in (output / "mens-hoops/index.html").read_text()
    assert "hoops-boston" in (output / "editions/boston/mens-hoops/index.html").read_text()
    assert "https://thedailysportspage.com/mens-hoops/" in (output / "sitemap.xml").read_text()
    assert "/subscriber/current/mens-hoops/" in (
        output / "subscriber/mens-hoops/index.html"
    ).read_text()
    assert "/mens-hoops/" in (output / "editions/mens-hoops/index.html").read_text()


def test_legacy_slashless_app_routes_redirect_for_every_sport(tmp_path: Path) -> None:
    build = tmp_path / "build"
    football = tmp_path / "football"
    static = tmp_path / "static"
    _write_edition(build, "2026-11-06")
    _write_football_edition(football, "2026-11-06")
    static.mkdir()

    output = tmp_path / "dist"
    assemble(build, football, static, tmp_path / "previous", output)

    for sport in ("football", "ncaaf", "nhl", "nba", "mens-hoops"):
        subscriber_alias = (output / "subscriber" / sport / "index.html").read_text()
        market_alias = (output / "editions" / sport / "index.html").read_text()
        assert f"/subscriber/current/{sport}/" in subscriber_alias
        assert f"/{sport}/" in market_alias


def test_subscription_panels_span_the_newspaper_grid() -> None:
    css = Path("static/css/subscription.css").read_text(encoding="utf-8")
    panel_rule = css.split(".free-archive {", maxsplit=1)[1].split("}", maxsplit=1)[0]
    assert "grid-column: 1 / -1" in panel_rule
    assert "min-width: 0" in panel_rule
