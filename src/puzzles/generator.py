from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import random
import shutil
import string
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import chess
import chess.svg
from jinja2 import Environment, FileSystemLoader, select_autoescape

from src.markets import DEFAULT_MARKET, MARKETS
from src.puzzles.daily_content import CONTENT_VERSION, SIGNS, DailyPuzzleContentGenerator
from src.puzzles.sports_quotes import daily_sports_quote
from src.puzzles.sportzballz import best_daily_pick
from src.rendering.edition_meta import daypart_edition, format_eastern_time, volume_number

EASTERN = ZoneInfo("America/New_York")
# Independent from content generation: bump this when the serialized page
# structure changes so existing immutable archive snapshots remain untouched.
ARCHIVE_REVISION = 12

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
            "The long diagonal makes the queen's capture on g7 untouchable and seals every escape."
        ),
    },
    {
        "fen": "6k1/5ppp/7Q/8/3B4/8/8/6K1 w - - 0 1",
        "prompt": "White to move and mate in one.",
        "hint": "The bishop and queen are already working together.",
        "explanation": (
            "Qxg7 is protected by the bishop and leaves the black king without a legal reply."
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
            "With an opening hand and a five-card major, begin by naming the spade suit."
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

JOKE_LIBRARY = Path(__file__).resolve().parents[2] / "data" / "puzzles" / "jokes.json"
CHESS_LIBRARY = Path(__file__).resolve().parents[2] / "data" / "puzzles" / "chess.json"
COMIC_LIBRARY = Path(__file__).resolve().parents[2] / "data" / "puzzles" / "comics.json"
SCRAMBLED_EGGS_LIBRARY = Path(__file__).resolve().parents[2] / "data" / "puzzles" / "scrambled-eggs.json"


def _seed(day: date, namespace: str) -> int:
    digest = hashlib.sha256(f"tdsp:{namespace}:{day.isoformat()}".encode()).digest()
    return int.from_bytes(digest[:8], "big")


def _scrambled_eggs(day: date) -> dict[str, Any]:
    """Build a deterministic daily word jumble with a letter-by-letter final answer."""
    library = json.loads(SCRAMBLED_EGGS_LIBRARY.read_text(encoding="utf-8"))
    words = library["words"]
    final_answers = library["final_answers"]
    rng = random.Random(_seed(day, "scrambled-eggs"))
    final_answer = rng.choice(final_answers)
    entries = []
    used_words: set[str] = set()

    for letter in final_answer:
        candidates = [
            (word["answer"], index)
            for word in words
            for index, char in enumerate(word["answer"])
            if char == letter and word["answer"] not in used_words
        ]
        if not candidates:
            raise ValueError(f"No word-bank entry can supply letter {letter!r}")
        answer, marked_index = rng.choice(candidates)
        used_words.add(answer)
        scrambled = list(answer)
        for _ in range(20):
            rng.shuffle(scrambled)
            if "".join(scrambled) != answer:
                break
        else:
            raise ValueError(f"Could not scramble {answer!r} into a different arrangement")
        clue = next(word["clue"] for word in words if word["answer"] == answer)
        entries.append(
            {
                "scrambled": "".join(scrambled),
                "clue": clue,
                "answer": answer,
                "marked_position": marked_index + 1,
                "marked_letter": letter,
            }
        )

    final_clue = next(
        (word["clue"] for word in words if word["answer"] == final_answer),
        f"A sports word built from the marked letters: {final_answer}",
    )
    return {"entries": entries, "final_answer": final_answer, "final_clue": final_clue}


def _chess(day: date) -> dict[str, Any]:
    library = json.loads(CHESS_LIBRARY.read_text(encoding="utf-8"))["puzzles"]
    # Walk the full 7,420-record library in date order; positions do not repeat for 20 years.
    anchor = date(2026, 12, 3).toordinal()
    selected = dict(library[(day.toordinal() - anchor) % len(library)])
    board = chess.Board(selected["fen"])
    variation = []
    for uci in selected["moves"].split():
        move = chess.Move.from_uci(uci)
        if move not in board.legal_moves:
            raise ValueError(f"Invalid move {uci} in chess puzzle {selected['id']}")
        variation.append(board.san(move))
        board.push(move)
    selected["solution"] = variation[0]
    selected["explanation"] = "Best line: " + " ".join(variation)
    selected["prompt"] = (
        f"{'White' if chess.Board(selected['fen']).turn else 'Black'} to move. "
        "Find the best continuation."
    )
    selected["hint"] = f"Puzzle theme: {', '.join(selected['themes'][:3]) or 'tactics'}"
    board = chess.Board(selected["fen"])
    selected["board_svg"] = chess.svg.board(
        board,
        coordinates=False,
        size=None,
        colors={"square light": "#eee5cf", "square dark": "#8f775c"},
    )
    selected["solution_line"] = variation
    return selected


def _bridge(day: date, previously_used: set[str] | None = None) -> dict[str, Any]:
    suit_names = ("spades", "hearts", "diamonds", "clubs")
    ranks = ("A", "K", "Q", "J", "10", "9", "8", "7", "6", "5", "4", "3", "2")
    deck = [(suit, rank) for suit in suit_names for rank in ranks]
    point_values = {"A": 4, "K": 3, "Q": 2, "J": 1}
    used = previously_used or set()

    def format_hand(cards: list[tuple[str, str]]) -> dict[str, str]:
        return {
            suit: " ".join(rank for rank in ranks if (suit, rank) in cards) or "—"
            for suit in suit_names
        }

    hands: dict[str, dict[str, str]] | None = None
    hcp = 0
    for attempt in range(1000):
        shuffled = list(deck)
        rng = random.Random(_seed(day, f"bridge-deal-{attempt}"))  # noqa: S311
        rng.shuffle(shuffled)
        candidate = shuffled[:13]
        candidate_hcp = sum(point_values.get(rank, 0) for _, rank in candidate)
        if 13 <= candidate_hcp <= 21:
            remaining = shuffled[13:]
            candidate_hands = {
                "south": format_hand(candidate),
                "north": format_hand(remaining[0:13]),
                "east": format_hand(remaining[13:26]),
                "west": format_hand(remaining[26:39]),
            }
            fingerprint = hashlib.sha256(
                json.dumps(candidate_hands, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
            if fingerprint not in used:
                hands, hcp = candidate_hands, candidate_hcp
                break
    if hands is None:
        raise ValueError(f"Could not construct a playable South bridge hand for {day}")
    lengths = [len(hands["south"][suit].split()) for suit in suit_names]
    balanced = sorted(lengths, reverse=True) in ([4, 3, 3, 3], [4, 4, 3, 2], [5, 3, 3, 2])
    if hcp >= 22:
        answer = "2♣"
        explanation = f"South has {hcp} high-card points, a strong opening that begins with 2♣."
    elif 20 <= hcp <= 21 and balanced:
        answer = "2NT"
        explanation = (
            f"South has {hcp} high-card points and a balanced shape, fitting a 20–21 2NT opening."
        )
    elif 15 <= hcp <= 17 and balanced:
        answer = "1NT"
        explanation = (
            f"South has {hcp} high-card points and a balanced shape, fitting a 15–17 1NT opening."
        )
    elif hcp >= 13:
        suit_order = sorted(
            suit_names,
            key=lambda suit: (len(hands["south"][suit].split()), suit in ("spades", "hearts")),
            reverse=True,
        )
        suit_symbols = {"spades": "♠", "hearts": "♥", "diamonds": "♦", "clubs": "♣"}
        suit = suit_order[0]
        answer = "1" + suit_symbols[suit]
        explanation = (
            f"South has {hcp} high-card points. Open the longest suit, "
            f"{suit_symbols[suit]}, at the one level."
        )
    else:
        answer = "Pass"
        explanation = f"South has {hcp} high-card points, below the usual opening threshold."
    vulnerability_rng = random.Random(  # noqa: S311 - reproducible daily choice
        _seed(day, "bridge-vulnerability")
    )
    vulnerability = vulnerability_rng.choice(
        ("Neither side", "North–South", "East–West", "Both sides")
    )
    return {
        "dealer": "South",
        "vulnerability": vulnerability,
        "auction_rows": (("—", "—", "—", "?"),),
        "hands": hands,
        "question": "What should South open in a standard 5-card-major system?",
        "answer": answer,
        "explanation": explanation,
        "opening_lead": "No lead yet — this is an opening-bid problem.",
        "high_card_points": hcp,
    }


def _cryptogram(
    day: date, quote: str, attribution: str = "Daily Sports Page Staff"
) -> dict[str, Any]:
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


def _offline_daily_content(day: date) -> dict[str, Any]:
    """Provide deterministic, date-unique fixture content for tests without network calls."""
    stamp = day.isoformat()
    return {
        "edition_date": stamp,
        "content_version": CONTENT_VERSION,
        "cryptogram": {"quote": f"A fresh test sports puzzle prepared for edition {stamp}"},
        "joke": {
            "setup": f"Why did the test scoreboard stay up on {stamp}?",
            "punchline": f"It was waiting for edition {stamp} to finish.",
        },
        "astrology": {
            sign.casefold(): (
                f"For {stamp}, {sign} gets a fresh playful outlook and a small reason to smile."
            )
            for sign in SIGNS
        },
        "comic": {
            "panels": [
                {
                    "scene": f"Pop and Jo share a new sports-page moment for {stamp}.",
                    "speaker": "Jo",
                    "dialogue": f"Panel one, {stamp}.",
                },
                {
                    "scene": f"The game-day conversation changes on {stamp}.",
                    "speaker": "Pop",
                    "dialogue": f"Panel two, {stamp}.",
                },
                {
                    "scene": f"Pop smiles at the latest score on {stamp}.",
                    "speaker": "Jo",
                    "dialogue": f"Panel three, {stamp}.",
                },
            ]
        },
    }


def puzzle_page(
    day: date,
    daily_content: dict[str, Any],
    previous_edition: dict[str, Any] | None = None,
    *,
    used_bridge_deals: set[str] | None = None,
) -> dict[str, Any]:
    cryptogram_content = daily_content["cryptogram"]
    cryptogram = _cryptogram(
        day,
        str(cryptogram_content["quote"]),
        str(cryptogram_content.get("attribution", "Daily Sports Page Staff")),
    )
    yesterday = None
    if previous_edition:
        try:
            previous_date = date.fromisoformat(str(previous_edition["edition_date"])[:10])
            if previous_date < day:
                yesterday = {
                    "date": previous_date,
                    "chess": previous_edition["chess"]["solution"],
                    "bridge": previous_edition["bridge"]["answer"],
                    "cryptogram": previous_edition["cryptogram"]["answer"].title(),
                }
                if previous_edition.get("jumble", {}).get("final_answer"):
                    yesterday["jumble"] = previous_edition["jumble"]["final_answer"]
        except (KeyError, TypeError, ValueError):
            yesterday = None
    return {
        "edition_date": day,
        "content_version": daily_content.get("content_version", CONTENT_VERSION),
        "archive_revision": ARCHIVE_REVISION,
        "generated_at": datetime.now(EASTERN),
        "market_slug": DEFAULT_MARKET.slug,
        "market_label": DEFAULT_MARKET.label,
        "canonical_path": "/subscriber/current/puzzles/",
        "chess": _chess(day),
        "bridge": _bridge(day, previously_used=used_bridge_deals),
        "cryptogram": cryptogram,
        "jumble": _scrambled_eggs(day),
        "sportzballz_pick": None,
        "joke": daily_content["joke"],
        "astrology": {sign: daily_content["astrology"][sign.casefold()] for sign in SIGNS},
        "comic": {
            "title": "Pop & Jo",
            "date": day.strftime("%B %-d, %Y"),
            "image": f"/subscriber/current/puzzles/sportzballz-{day.isoformat()}.png",
            "original": True,
            "panels": daily_content["comic"]["panels"],
        },
        "yesterday": yesterday,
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
    cache_dir: Path = Path("build/ai-cache/puzzle-daily")
    previous_edition_path: Path | None = None
    history_seed_dir: Path | None = None
    retry_art_until_approved: bool = False
    require_prepared_art: bool = False

    def generate(self, output_dir: Path) -> Path:
        previous_edition = None
        if self.previous_edition_path and self.previous_edition_path.exists():
            try:
                previous_edition = json.loads(
                    self.previous_edition_path.read_text(encoding="utf-8")
                )
            except json.JSONDecodeError:
                previous_edition = None
        content_generator = DailyPuzzleContentGenerator(
            cache_dir=self.cache_dir,
            retry_art_until_approved=self.retry_art_until_approved,
            require_prepared_art=self.require_prepared_art,
        )
        try:
            historical_editions = []
            if self.history_seed_dir and self.history_seed_dir.exists():
                for edition_path in sorted(self.history_seed_dir.glob("**/edition.json")):
                    try:
                        historical_editions.append(
                            json.loads(edition_path.read_text(encoding="utf-8"))
                        )
                    except json.JSONDecodeError:
                        continue
            content_generator.seed_history(self.edition_date, historical_editions)
            used_bridge_deals = content_generator.used_bridge_deals(
                self.edition_date, previous_edition
            )
            daily_content, image_path = content_generator.generate(
                self.edition_date, previous_edition=previous_edition
            )
            # Prepared FUN! artifacts can predate the sports-quote change. Upgrade
            # only the cryptogram, retaining the approved art and all other copy.
            same_day = (
                previous_edition
                and str(previous_edition.get("edition_date", ""))[:10] == self.edition_date.isoformat()
                and int(previous_edition.get("archive_revision", 0)) >= 12
            )
            if not same_day and not daily_content["cryptogram"].get("attribution"):
                history = content_generator._load_history()
                used = content_generator._historical_text_signatures(history)
                daily_content["cryptogram"] = daily_sports_quote(self.edition_date, used_signatures=used)
                content_generator._record(self.edition_date, daily_content, image_path.read_bytes())
            page = puzzle_page(
                self.edition_date,
                copy.deepcopy(daily_content),
                previous_edition,
                used_bridge_deals=used_bridge_deals,
            )
            if same_day:
                page["cryptogram"] = copy.deepcopy(previous_edition["cryptogram"])
            # SportzBallz is an optional live source: a temporary outage must
            # never prevent the rest of the daily FUN! edition from publishing.
            page["sportzballz_pick"] = best_daily_pick(self.edition_date)
            content_generator.record_bridge_deal(self.edition_date, page["bridge"]["hands"])
        finally:
            content_generator.close()
        output_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(image_path, output_dir / image_path.name)
        return render_puzzle_page(page, output_dir)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", type=date.fromisoformat, default=date.today())
    parser.add_argument("--build-dir", type=Path, default=Path("build/puzzles"))
    parser.add_argument("--previous-edition-json", type=Path)
    parser.add_argument("--cache-dir", type=Path, default=Path("build/ai-cache/puzzle-daily"))
    parser.add_argument("--history-seed-dir", type=Path)
    parser.add_argument(
        "--retry-art-until-approved",
        action="store_true",
        help="Keep generating and reviewing comic art until it passes review.",
    )
    parser.add_argument(
        "--require-prepared-art",
        action="store_true",
        help="Fail instead of generating new FUN! text or comic art if today's prepared artifact is missing.",
    )
    args = parser.parse_args()
    path = PuzzleEditionGenerator(
        args.date,
        cache_dir=args.cache_dir,
        previous_edition_path=args.previous_edition_json,
        history_seed_dir=args.history_seed_dir,
        retry_art_until_approved=args.retry_art_until_approved,
        require_prepared_art=args.require_prepared_art,
    ).generate(args.build_dir)
    print(f"Puzzle edition rendered to {path}")


if __name__ == "__main__":
    main()
