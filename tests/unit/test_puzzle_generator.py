import json
from datetime import date
from pathlib import Path

import chess

from src.puzzles.generator import JOKE_LIBRARY, puzzle_page, render_puzzle_page


def test_daily_puzzles_are_deterministic_and_change_by_date() -> None:
    first = puzzle_page(date(2026, 11, 30))
    repeated = puzzle_page(date(2026, 11, 30))
    following = puzzle_page(date(2026, 12, 1))

    assert first["cryptogram"] == repeated["cryptogram"]
    assert first["bridge"] == repeated["bridge"]
    assert first["cryptogram"]["encoded"] != first["cryptogram"]["answer"]
    assert first["cryptogram"] != following["cryptogram"]
    assert first["joke"] == repeated["joke"]


def test_original_joke_library_covers_a_full_year_without_duplicates() -> None:
    jokes = json.loads(JOKE_LIBRARY.read_text(encoding="utf-8"))["jokes"]
    identities = {(joke["setup"].lower(), joke["punchline"].lower()) for joke in jokes}

    assert len(jokes) == 365
    assert len(identities) == 365


def test_daily_chess_puzzle_uses_valid_library_variation() -> None:
    puzzle = puzzle_page(date(2026, 11, 30))["chess"]
    board = chess.Board(puzzle["fen"])
    sans = []
    for uci in puzzle["moves"].split():
        move = chess.Move.from_uci(uci)
        assert move in board.legal_moves
        sans.append(board.san(move))
        board.push(move)

    assert puzzle["solution"] == sans[0]
    assert puzzle["solution_line"] == sans
    assert "Best line:" in puzzle["explanation"]


def test_daily_comic_changes_by_day_and_includes_sportzballz() -> None:
    first = puzzle_page(date(2026, 12, 3))["comic"]
    following = puzzle_page(date(2026, 12, 4))["comic"]

    assert first["title"] == "Sportzballz"
    assert first["original"] is True
    assert first["image"] == "/static/puzzles/comics/sportzballz-2026-12-03.png"
    assert first != following
    assert following["source"].startswith("https://www.loc.gov/")


def test_bridge_deal_contains_every_card_once() -> None:
    bridge = puzzle_page(date(2026, 11, 30))["bridge"]
    cards = []
    for hand in bridge["hands"].values():
        hand_cards = [
            (suit, rank)
            for suit, holding in hand.items()
            for rank in holding.split()
            if rank != "—"
        ]
        assert len(hand_cards) == 13
        cards.extend(hand_cards)

    assert len(cards) == 52
    assert len(set(cards)) == 52


def test_renders_newspaper_puzzle_page(tmp_path: Path) -> None:
    page = puzzle_page(date(2026, 11, 30))
    html = render_puzzle_page(page, tmp_path).read_text()

    assert "FUN!" in html
    assert "The Puzzle Page" not in html
    assert 'id="chess"' in html
    assert 'id="bridge"' in html
    assert 'class="bridge-deal"' in html
    assert "The bidding" in html
    assert "Opening lead:" in html
    assert 'id="cryptogram"' in html
    assert 'id="joke"' in html
    assert "Joke of the Day" in html
    assert "Daily Sports Page Staff" in html
    assert "Yesterday’s Answers" in html
    assert '<svg xmlns="http://www.w3.org/2000/svg"' in html
    assert "chess-square" not in html
    assert 'class="crypto-word"' in html
    assert "crypto-space" not in html
    assert 'data-crypto-action="check"' in html
    assert 'href="/subscriber/current/puzzles/"' in html
    assert (tmp_path / "edition.json").exists()
