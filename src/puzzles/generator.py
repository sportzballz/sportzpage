from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import string
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import chess
import chess.svg
from jinja2 import Environment, FileSystemLoader, select_autoescape

from src.markets import DEFAULT_MARKET, MARKETS
from src.rendering.edition_meta import daypart_edition, format_eastern_time, volume_number

EASTERN = ZoneInfo("America/New_York")

CHESS_PUZZLES = (
    {
        "fen": "6k1/5ppp/7Q/8/8/2B5/8/6K1 w - - 0 1",
        "prompt": "White to move and mate in one.",
        "hint": "The bishop quietly protects the mating square.",
        "explanation": (
            "The queen captures on g7 with protection from the bishop. "
            "The king has no legal flight square."
        ),
    },
    {
        "fen": "6k1/5ppp/7Q/8/8/8/1B6/6K1 w - - 0 1",
        "prompt": "White to move and mate in one.",
        "hint": "Look for the capture beside the king.",
        "explanation": (
            "The long diagonal makes the queen's capture on g7 untouchable "
            "and seals every escape."
        ),
    },
    {
        "fen": "6k1/5ppp/7Q/8/3B4/8/8/6K1 w - - 0 1",
        "prompt": "White to move and mate in one.",
        "hint": "The bishop and queen are already working together.",
        "explanation": (
            "Qxg7 is protected by the bishop and leaves the black king "
            "without a legal reply."
        ),
    },
)

BRIDGE_PUZZLES = (
    {
        "dealer": "South",
        "vulnerability": "Neither side",
        "auction_rows": (("—", "—", "—", "?"),),
        "hand": {"spades": "A 8 4", "hearts": "K Q 7", "diamonds": "A J 6", "clubs": "Q 10 8 3"},
        "question": "What is your opening bid?",
        "answer": "1NT",
        "explanation": (
            "The hand is balanced with 16 high-card points, squarely within "
            "a standard 15–17 point one-notrump range."
        ),
    },
    {
        "dealer": "South",
        "vulnerability": "North–South",
        "auction_rows": (("—", "—", "—", "?"),),
        "hand": {"spades": "A K J 9 6", "hearts": "8 4", "diamonds": "K Q 7", "clubs": "9 6 2"},
        "question": "What is your opening bid?",
        "answer": "1♠",
        "explanation": (
            "With an opening hand and a five-card major, begin by naming "
            "the spade suit."
        ),
    },
    {
        "dealer": "South",
        "vulnerability": "East–West",
        "auction_rows": (("1♦", "Pass", "Pass", "?"),),
        "hand": {"spades": "K Q 10 7 4", "hearts": "A 9 5", "diamonds": "8 3", "clubs": "J 7 2"},
        "question": "What is your call?",
        "answer": "1♠",
        "explanation": (
            "Overcall one spade. The hand has a sound five-card suit and "
            "enough strength to compete at the one level."
        ),
    },
    {
        "dealer": "South",
        "vulnerability": "Both sides",
        "auction_rows": (("—", "—", "—", "?"),),
        "hand": {"spades": "A K Q", "hearts": "A J 8", "diamonds": "K Q 9", "clubs": "A 10 7 4"},
        "question": "What is your opening bid?",
        "answer": "2♣",
        "explanation": (
            "This balanced 23-point hand is too strong for a one-notrump opening. "
            "Start with the artificial strong two-club bid."
        ),
    },
)

CRYPTOGRAMS = (
    (
        "A good box score tells the story before the first cup of coffee is gone.",
        "Daily Sports Page Staff",
    ),
    ("The longest season is measured one morning paper at a time.", "Daily Sports Page Staff"),
    (
        "Yesterday's numbers become today's arguments around the breakfast table.",
        "Daily Sports Page Staff",
    ),
    ("Every game leaves behind a story hidden in the scorebook.", "Daily Sports Page Staff"),
    (
        "A quiet morning and a crowded sports page make excellent company.",
        "Daily Sports Page Staff",
    ),
    (
        "The standings remember every victory, but fans remember how it felt.",
        "Daily Sports Page Staff",
    ),
    (
        "There is always another game, another inning and another edition.",
        "Daily Sports Page Staff",
    ),
)

JOKES = (
    (
        "Why did the relief pitcher bring a newspaper to the bullpen?",
        "He wanted something to read between editions.",
    ),
    (
        "Why was the box score such a good storyteller?",
        "It always knew how to get to the point — one run at a time.",
    ),
    (
        "What did the football coach order with his morning coffee?",
        "A fresh set of downs.",
    ),
    (
        "Why did the basketball player subscribe to the morning paper?",
        "He liked getting the scoop before the opening tip.",
    ),
    (
        "Why did the hockey puck refuse to read the standings?",
        "It was tired of being pushed around the table.",
    ),
    (
        "What is a sportswriter's favorite breakfast?",
        "A bowl of scoops with a side of breaking news.",
    ),
    (
        "Why did the umpire take the newspaper to home plate?",
        "He wanted to make the right call after reviewing the edition.",
    ),
    (
        "Why was the newspaper invited into the locker room?",
        "It always had good coverage.",
    ),
    (
        "What did the scoreboard say after a long night?",
        "Do not worry — tomorrow's paper will explain everything.",
    ),
    (
        "Why did the fan read the sports page backward?",
        "He wanted to see his team come from behind.",
    ),
)

def _seed(day: date, namespace: str) -> int:
    digest = hashlib.sha256(f"tdsp:{namespace}:{day.isoformat()}".encode()).digest()
    return int.from_bytes(digest[:8], "big")


def _chess(day: date) -> dict[str, Any]:
    selected = dict(CHESS_PUZZLES[_seed(day, "chess") % len(CHESS_PUZZLES)])
    board = chess.Board(selected["fen"])
    mating_moves = []
    for move in board.legal_moves:
        san = board.san(move)
        candidate = board.copy()
        candidate.push(move)
        if candidate.is_checkmate():
            mating_moves.append(san)
    if len(mating_moves) != 1:
        raise ValueError("Daily chess puzzle must have exactly one mating move")
    selected["solution"] = mating_moves[0]
    selected["board_svg"] = chess.svg.board(
        board,
        coordinates=False,
        size=None,
        colors={"square light": "#eee5cf", "square dark": "#8f775c"},
    )
    return selected


def _bridge(day: date) -> dict[str, Any]:
    selected = dict(BRIDGE_PUZZLES[_seed(day, "bridge") % len(BRIDGE_PUZZLES)])
    suit_names = ("spades", "hearts", "diamonds", "clubs")
    ranks = ("A", "K", "Q", "J", "10", "9", "8", "7", "6", "5", "4", "3", "2")
    south_cards = {
        (suit, rank)
        for suit in suit_names
        for rank in selected["hand"][suit].split()
    }
    remaining = [
        (suit, rank)
        for suit in suit_names
        for rank in ranks
        if (suit, rank) not in south_cards
    ]
    rng = random.Random(_seed(day, "bridge-deal"))  # noqa: S311 - reproducible daily deal
    rng.shuffle(remaining)

    def format_hand(cards: list[tuple[str, str]]) -> dict[str, str]:
        return {
            suit: " ".join(rank for rank in ranks if (suit, rank) in cards) or "—"
            for suit in suit_names
        }

    selected["hands"] = {
        "south": selected["hand"],
        "north": format_hand(remaining[0:13]),
        "east": format_hand(remaining[13:26]),
        "west": format_hand(remaining[26:39]),
    }
    selected["opening_lead"] = "Not yet determined — this is a bidding problem."
    return selected


def _cryptogram(day: date) -> dict[str, Any]:
    quote, attribution = CRYPTOGRAMS[_seed(day, "cryptogram") % len(CRYPTOGRAMS)]
    rng = random.Random(_seed(day, "cipher"))  # noqa: S311 - reproducible puzzle, not security
    plain = list(string.ascii_uppercase)
    cipher = plain[:]
    while True:
        rng.shuffle(cipher)
        if all(left != right for left, right in zip(plain, cipher)):  # noqa: B905
            break
    mapping = dict(zip(plain, cipher))  # noqa: B905
    encoded = "".join(mapping.get(char.upper(), char) for char in quote)
    return {
        "encoded": encoded,
        "answer": quote.upper(),
        "attribution": attribution,
        "hint_letter": next(char for char in quote.upper() if char.isalpha()),
        "hint_value": mapping[next(char for char in quote.upper() if char.isalpha())],
    }


def _joke(day: date) -> dict[str, str]:
    setup, punchline = JOKES[_seed(day, "joke") % len(JOKES)]
    return {"setup": setup, "punchline": punchline}


def puzzle_page(day: date) -> dict[str, Any]:
    return {
        "edition_date": day,
        "generated_at": datetime.now(EASTERN),
        "market_slug": DEFAULT_MARKET.slug,
        "market_label": DEFAULT_MARKET.label,
        "canonical_path": "/subscriber/current/puzzles/",
        "chess": _chess(day),
        "bridge": _bridge(day),
        "cryptogram": _cryptogram(day),
        "joke": _joke(day),
        "yesterday": {
            "date": day - timedelta(days=1),
            "chess": _chess(day - timedelta(days=1))["solution"],
            "bridge": _bridge(day - timedelta(days=1))["answer"],
            "cryptogram": _cryptogram(day - timedelta(days=1))["answer"].title(),
        },
    }


def render_puzzle_page(data: dict[str, Any], output_dir: Path) -> Path:
    env = Environment(
        loader=FileSystemLoader("templates"),
        autoescape=select_autoescape(["html", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.globals.update(
        cloudflare_web_analytics_token=os.getenv("CLOUDFLARE_WEB_ANALYTICS_TOKEN", ""),
        format_eastern_time=format_eastern_time,
        daypart_edition=daypart_edition,
        volume_number=volume_number,
        markets=MARKETS,
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "edition.json").write_text(json.dumps(data, default=str, indent=2))
    path = output_dir / "index.html"
    path.write_text(env.get_template("puzzles.html.j2").render(page=data))
    return path


@dataclass
class PuzzleEditionGenerator:
    edition_date: date

    def generate(self, output_dir: Path) -> Path:
        return render_puzzle_page(puzzle_page(self.edition_date), output_dir)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", type=date.fromisoformat, default=date.today())
    parser.add_argument("--build-dir", type=Path, default=Path("build/puzzles"))
    args = parser.parse_args()
    path = PuzzleEditionGenerator(args.date).generate(args.build_dir)
    print(f"Puzzle edition rendered to {path}")


if __name__ == "__main__":
    main()
