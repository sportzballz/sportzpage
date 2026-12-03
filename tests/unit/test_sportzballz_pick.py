from datetime import date

from src.puzzles import sportzballz


def _card(selection: str, matchup: str, details: str) -> str:
    return f"""<section aria-label='Ballz Pick of the Day' class='official-pick'>
      <h2>{selection}</h2><p>{matchup}</p><p>{details}</p><small>Locks at game start · PENDING SCHEDULED</small>
    </section>"""


def test_best_daily_pick_chooses_highest_ev_from_current_day(monkeypatch) -> None:
    monkeypatch.setattr(
        sportzballz,
        "PICK_PAGES",
        {"NBA": "https://example.test/nba", "NFL": "https://example.test/nfl"},
    )
    pages = {
        "https://example.test/nba": _card(
            "CHI +136",
            "Cleveland Cavaliers at Chicago Bulls · Thu, Dec 03 · 8:00 PM EST",
            "Moneyline · +136 · 62.2% probability · +46.9% EV",
        ),
        "https://example.test/nfl": _card(
            "LA -101",
            "KC at LA · Thu, Dec 03 · 8:15 PM EST",
            "Moneyline · -101 · 63.0% probability · +25.5% EV",
        ),
    }

    class Response:
        def __init__(self, text: str) -> None:
            self.text = text

        def raise_for_status(self) -> None:
            pass

    monkeypatch.setattr(
        sportzballz.requests,
        "get",
        lambda url, **_kwargs: Response(pages[url]),
    )

    pick = sportzballz.best_daily_pick(date(2026, 12, 3))

    assert pick is not None
    assert pick["sport"] == "NBA"
    assert pick["selection"] == "CHI +136"
    assert pick["expected_value_pct"] == 46.9
    assert pick["probability"] == 62.2


def test_stale_or_non_same_day_pick_is_ignored(monkeypatch) -> None:
    monkeypatch.setattr(sportzballz, "PICK_PAGES", {"Hoopz": "https://example.test/hoopz"})

    class Response:
        text = _card(
            "TEAM +2.5",
            "Team A at Team B · Wed, Nov 11 · 8:00 PM ET",
            "Spread · -110 · 55.0% probability · +5.0% EV",
        )

        def raise_for_status(self) -> None:
            pass

    monkeypatch.setattr(sportzballz.requests, "get", lambda *_args, **_kwargs: Response())

    assert sportzballz.best_daily_pick(date(2026, 12, 3)) is None
