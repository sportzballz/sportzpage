import base64
import hashlib
import json
import re
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path

import chess
import httpx
import pytest
from PIL import Image

from src.puzzles.daily_content import (
    CONTENT_VERSION,
    SIGNS,
    DailyContentError,
    DailyPuzzleContentGenerator,
)
from src.puzzles.generator import (
    JOKE_LIBRARY,
    _bridge,
    _offline_daily_content,
    puzzle_page,
    render_puzzle_page,
)


def test_daily_puzzles_are_deterministic_and_change_by_date() -> None:
    first = puzzle_page(date(2026, 11, 30), _offline_daily_content(date(2026, 11, 30)))
    repeated = puzzle_page(date(2026, 11, 30), _offline_daily_content(date(2026, 11, 30)))
    following = puzzle_page(date(2026, 12, 1), _offline_daily_content(date(2026, 12, 1)))

    assert first["cryptogram"] == repeated["cryptogram"]
    assert first["archive_revision"] == 12
    assert first["jumble"] == repeated["jumble"]
    assert first["jumble"] != following["jumble"]
    assert first["jumble"]["final_clue"]
    assert first["bridge"] == repeated["bridge"]
    assert first["cryptogram"]["encoded"] != first["cryptogram"]["answer"]
    assert first["cryptogram"] != following["cryptogram"]
    assert first["joke"] == repeated["joke"]
    assert first["joke"] != following["joke"]
    assert first["astrology"] != following["astrology"]
    assert first["comic"]["panels"] != following["comic"]["panels"]
    assert first["chess"]["id"] != following["chess"]["id"]


def test_scrambled_eggs_are_valid_and_unique_for_a_year() -> None:
    start = date(2026, 12, 4)
    puzzles = [
        puzzle_page(day, _offline_daily_content(day))["jumble"]
        for day in (start + timedelta(days=offset) for offset in range(365))
    ]
    signatures = {
        (puzzle["final_answer"], tuple(entry["scrambled"] for entry in puzzle["entries"]))
        for puzzle in puzzles
    }

    assert len(signatures) == 365
    for puzzle in puzzles:
        assert len(puzzle["entries"]) == len(puzzle["final_answer"])
        assert "".join(entry["marked_letter"] for entry in puzzle["entries"]) == puzzle["final_answer"]
        for entry in puzzle["entries"]:
            assert sorted(entry["scrambled"]) == sorted(entry["answer"])
            assert entry["scrambled"] != entry["answer"]
            assert entry["answer"][entry["marked_position"] - 1] == entry["marked_letter"]


def test_daily_content_defaults_to_terra_and_sunburst(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("AI_MODEL", raising=False)
    monkeypatch.delenv("PUZZLE_IMAGE_MODEL", raising=False)
    generator = DailyPuzzleContentGenerator(cache_dir=tmp_path, api_key="unused")
    try:
        assert generator._text_model == "gpt-6.1-terra"
        assert generator._image_model == "gpt-image-2.6-sunburst"
    finally:
        generator.close()


def test_prepared_art_mode_keeps_retrying_text_after_three_collisions(
    tmp_path: Path, monkeypatch
) -> None:
    generator = DailyPuzzleContentGenerator(
        cache_dir=tmp_path,
        api_key="test",
        retry_art_until_approved=True,
    )
    attempts = []
    drafts = [
        {"signature": "repeated"},
        {"signature": "repeated"},
        {"signature": "repeated"},
        {"signature": "fresh"},
    ]
    monkeypatch.setattr(
        generator, "_historical_text_signatures", lambda _history: {"repeated"}
    )
    monkeypatch.setattr(generator, "_recent_drafts", lambda _day, _history: [])
    monkeypatch.setattr(
        generator, "_request_text", lambda *_args: attempts.append(1) or drafts.pop(0)
    )
    monkeypatch.setattr(generator, "_validate_content", lambda _content: None)
    monkeypatch.setattr(generator, "_text_signatures", lambda content: [content["signature"]])
    monkeypatch.setattr(generator, "_collision_text", lambda _content, collision: collision or "")
    monkeypatch.setattr(
        generator, "_review_text", lambda _content: {"approved": True, "issues": []}
    )
    monkeypatch.setattr("src.puzzles.daily_content.time.sleep", lambda _seconds: None)

    try:
        result = generator._generate_unique_text(date(2026, 12, 10), {})
    finally:
        generator.close()

    assert result["signature"] == "fresh"
    assert result["cryptogram"]["attribution"]
    assert len(attempts) == 4


def test_original_joke_library_covers_a_full_year_without_duplicates() -> None:
    jokes = json.loads(JOKE_LIBRARY.read_text(encoding="utf-8"))["jokes"]
    identities = {(joke["setup"].lower(), joke["punchline"].lower()) for joke in jokes}

    assert len(jokes) == 365
    assert len(identities) == 365


def test_daily_chess_puzzle_uses_valid_library_variation() -> None:
    day = date(2026, 11, 30)
    puzzle = puzzle_page(day, _offline_daily_content(day))["chess"]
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


def test_daily_comic_is_original_and_uses_fresh_script_each_day() -> None:
    first_day = date(2026, 12, 3)
    following_day = date(2026, 12, 4)
    first = puzzle_page(first_day, _offline_daily_content(first_day))["comic"]
    following = puzzle_page(following_day, _offline_daily_content(following_day))["comic"]

    assert first["title"] == "Pop & Jo"
    assert first["original"] is True
    assert first["image"] == "/subscriber/current/puzzles/sportzballz-2026-12-03.png"
    assert first["panels"] != following["panels"]
    assert "source" not in first


def test_bridge_deal_contains_every_card_once() -> None:
    day = date(2026, 11, 30)
    bridge = puzzle_page(day, _offline_daily_content(day))["bridge"]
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
    next_day = day + timedelta(days=1)
    next_bridge = puzzle_page(next_day, _offline_daily_content(next_day))["bridge"]
    assert bridge["hands"] != next_bridge["hands"]

    fingerprint = hashlib.sha256(
        json.dumps(bridge["hands"], sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    replacement = _bridge(day, previously_used={fingerprint})
    assert replacement["hands"] != bridge["hands"]


def test_astrology_has_a_fresh_entry_for_every_sign() -> None:
    day = date(2026, 12, 3)
    page = puzzle_page(day, _offline_daily_content(day))

    assert set(page["astrology"]) == set(SIGNS)
    assert all(page["astrology"].values())


class _FakeOpenAIClient:
    def __init__(self) -> None:
        self.responses = 0
        self.images = 0
        self.prompts: list[str] = []

    def post(self, url: str, **kwargs: object) -> httpx.Response:
        if url.endswith("/responses"):
            self.responses += 1
            body = kwargs["json"]
            request_input = body.get("input", "")
            if isinstance(request_input, list):
                request_input = "\n".join(
                    str(item.get("text", ""))
                    for message in request_input
                    for item in message.get("content", [])
                    if item.get("type") == "input_text"
                )
            self.prompts.append(str(request_input))
            if "Copy desk review:" in body["input"] or "Visual art review:" in str(
                body["input"]
            ):
                content = {"approved": True, "issues": []}
            else:
                match = re.search(r"edition date (\d{4}-\d{2}-\d{2})", body["input"])
                assert match
                content = _offline_daily_content(date.fromisoformat(match.group(1)))
            response_body = {
                "output": [{"content": [{"type": "output_text", "text": json.dumps(content)}]}]
            }
        else:
            self.images += 1
            prompt = kwargs["json"]["prompt"]
            match = re.search(r"dated (\d{4}-\d{2}-\d{2})", prompt)
            assert match
            image = Image.new("RGB", (900, 600), (210, 198, 170))
            image_data = BytesIO()
            image.save(image_data, format="PNG")
            response_body = {
                "data": [{"b64_json": base64.b64encode(image_data.getvalue()).decode()}]
            }
        return httpx.Response(200, json=response_body, request=httpx.Request("POST", url))

    def get(self, url: str, **kwargs: object) -> httpx.Response:
        return httpx.Response(200, content=b"published-comic", request=httpx.Request("GET", url))


def test_comic_art_prompts_match_html_dialogue_overlay(tmp_path: Path) -> None:
    client = _FakeOpenAIClient()
    generator = DailyPuzzleContentGenerator(cache_dir=tmp_path, api_key="test", client=client)
    content = _offline_daily_content(date(2026, 12, 4))

    art_prompt = generator._image_prompt(content)
    assert "NO speech balloons" in art_prompt
    assert "No speech balloons, lettering, words" in art_prompt
    assert "avoid hand traps" in art_prompt

    review = generator._review_image(b"image-bytes", content)
    review_prompt = client.prompts[-1]
    assert review["approved"] is True
    assert "dialogue and variable-sized speech balloons have already been typeset" in review_prompt
    assert "The words are supposed to be visible" in review_prompt
    generator.close()


def test_comic_dialogue_is_baked_into_variable_sized_bubbles(tmp_path: Path) -> None:
    short = "Nice catch!"
    long = "That scoreboard has better eyesight than my old ballpark glasses."
    content = _offline_daily_content(date(2026, 12, 4))
    content["comic"]["panels"][0]["dialogue"] = short
    content["comic"]["panels"][1]["dialogue"] = long
    content["comic"]["panels"][2]["dialogue"] = short
    source = Image.new("RGB", (900, 600), (60, 80, 100))
    source_data = BytesIO()
    source.save(source_data, format="PNG")

    result = DailyPuzzleContentGenerator._composite_dialogue(source_data.getvalue(), content)
    with Image.open(BytesIO(result)) as output:
        assert output.format == "PNG"
        pixels = output.load()
        bubble_color = (255, 252, 242)
        bubble_tops = [
            min(
                y
                for x in range(panel * 300, (panel + 1) * 300)
                for y in range(100)
                if pixels[x, y] == bubble_color
            )
            for panel in range(3)
        ]
        bubble_areas = [
            sum(
                pixels[x, y] == bubble_color
                for x in range(panel * 300, (panel + 1) * 300)
                for y in range(0, 250)
            )
            for panel in range(3)
        ]
        assert all(top < 40 for top in bubble_tops)
        assert bubble_areas[1] > bubble_areas[0]
        assert bubble_areas[2] == bubble_areas[0]


def test_daily_content_is_unique_cached_and_includes_new_comic_art(tmp_path: Path) -> None:
    client = _FakeOpenAIClient()
    generator = DailyPuzzleContentGenerator(cache_dir=tmp_path, api_key="test", client=client)
    first_day = date(2026, 12, 3)
    first, first_image = generator.generate(first_day)
    repeated, repeated_image = generator.generate(first_day)
    following, following_image = generator.generate(date(2026, 12, 4))

    assert first == repeated
    assert first_image.read_bytes() == repeated_image.read_bytes()
    assert first["joke"] != following["joke"]
    assert first["cryptogram"] != following["cryptogram"]
    assert first["astrology"] != following["astrology"]
    assert first["comic"] != following["comic"]
    assert first_image.read_bytes() != following_image.read_bytes()
    assert client.responses == 6
    assert client.images == 2


def test_prepared_art_retry_continues_until_reviewer_approves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _FakeOpenAIClient()
    generator = DailyPuzzleContentGenerator(
        cache_dir=tmp_path,
        api_key="test",
        retry_art_until_approved=True,
        client=client,
    )
    reviews = 0
    prompts: list[str] = []
    request_image = generator._request_image

    def generate_image(prompt: str) -> bytes:
        prompts.append(prompt)
        return request_image(prompt)

    def review(image: bytes, content: dict[str, object]) -> dict[str, object]:
        nonlocal reviews
        reviews += 1
        if reviews < 5:
            return {"approved": False, "issues": [f"Fix issue {reviews}."]}
        return {"approved": True, "issues": []}

    monkeypatch.setattr(generator, "_review_image", review)
    monkeypatch.setattr(generator, "_request_image", generate_image)
    monkeypatch.setattr("src.puzzles.daily_content.time.sleep", lambda _seconds: None)

    _content, image = generator.generate(date(2026, 12, 4))

    assert reviews == 5
    assert client.images == 5
    assert "Fix issue 1." not in prompts[-1]
    assert "Fix issue 4." in prompts[-1]
    assert image.exists()


def test_publish_requires_prepared_content_and_art_without_regenerating(
    tmp_path: Path,
) -> None:
    client = _FakeOpenAIClient()
    generator = DailyPuzzleContentGenerator(
        cache_dir=tmp_path,
        api_key="test",
        require_prepared_art=True,
        client=client,
    )

    with pytest.raises(DailyContentError, match="artifact.*missing"):
        generator.generate(date(2026, 12, 4))

    prepared_content = _offline_daily_content(date(2026, 12, 4))
    prepared_content["content_version"] = CONTENT_VERSION
    (tmp_path / "2026-12-04.json").write_text(
        json.dumps(prepared_content), encoding="utf-8"
    )
    with pytest.raises(DailyContentError, match="comic art artifact.*missing"):
        generator.generate(date(2026, 12, 4))

    assert client.responses == 0
    assert client.images == 0


def test_same_day_retry_recovers_exact_published_content_without_ai_calls(tmp_path: Path) -> None:
    day = date(2026, 12, 3)
    prior_content = _offline_daily_content(day)
    edition = puzzle_page(day, prior_content)
    client = _FakeOpenAIClient()
    generator = DailyPuzzleContentGenerator(cache_dir=tmp_path, api_key="test", client=client)

    content, image = generator.generate(day, previous_edition=edition)

    assert content["joke"] == edition["joke"]
    assert content["cryptogram"]["quote"] == edition["cryptogram"]["answer"]
    assert content["astrology"] == {
        sign.casefold(): edition["astrology"][sign] for sign in SIGNS
    }
    assert image.read_bytes() == b"published-comic"
    assert client.responses == 0
    assert client.images == 0


def test_same_day_art_version_upgrade_preserves_published_text(tmp_path: Path) -> None:
    day = date(2026, 12, 4)
    old_content = _offline_daily_content(day)
    old_content["content_version"] = CONTENT_VERSION - 1
    edition = puzzle_page(day, old_content)
    client = _FakeOpenAIClient()
    generator = DailyPuzzleContentGenerator(cache_dir=tmp_path, api_key="test", client=client)

    content, image = generator.generate(day, previous_edition=edition)

    assert content["joke"] == edition["joke"]
    assert content["comic"]["panels"] == edition["comic"]["panels"]
    assert content["content_version"] == CONTENT_VERSION
    assert image.is_file()
    assert client.images == 1
    assert client.responses == 1  # art review only; no replacement daily copy


def test_same_day_old_content_is_regenerated_instead_of_recovered(tmp_path: Path) -> None:
    day = date(2026, 12, 3)
    old_edition = puzzle_page(day, _offline_daily_content(day))
    old_edition.pop("content_version")
    client = _FakeOpenAIClient()
    generator = DailyPuzzleContentGenerator(cache_dir=tmp_path, api_key="test", client=client)

    content, _image = generator.generate(day, previous_edition=old_edition)

    assert content["content_version"] == CONTENT_VERSION
    assert client.responses == 3
    assert client.images == 1


def test_history_keeps_replaced_same_day_text_and_image_hashes(tmp_path: Path) -> None:
    generator = DailyPuzzleContentGenerator(cache_dir=tmp_path, api_key="test")
    day = date(2026, 12, 3)
    first = _offline_daily_content(day)
    generator._record(day, first, b"old-art")
    second = _offline_daily_content(day)
    second["joke"] = {"setup": "new setup", "punchline": "new punchline"}
    generator._record(day, second, b"new-art")

    record = generator._load_history()["records"][0]
    assert set(record["text_signatures"]) == set(
        generator._text_signatures(first) + generator._text_signatures(second)
    )
    assert set(record["image_sha256s"]) == {
        hashlib.sha256(b"old-art").hexdigest(),
        hashlib.sha256(b"new-art").hexdigest(),
    }


def test_durable_history_merges_signatures_and_bridge_deals(tmp_path: Path) -> None:
    generator = DailyPuzzleContentGenerator(cache_dir=tmp_path, api_key="test")
    bridge = puzzle_page(date(2026, 12, 3), _offline_daily_content(date(2026, 12, 3)))["bridge"]
    generator._history_path().write_text(
        json.dumps(
            {
                "records": [
                    {
                        "date": "2026-12-02",
                        "text_signatures": ["local-signature"],
                        "image_sha256": "local-image",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    generator._archive_history_path().write_text(
        json.dumps(
            {
                "records": [
                    {
                        "date": "2026-12-02",
                        "text_signatures": ["archived-signature"],
                        "bridge_sha256": generator._bridge_hash(bridge["hands"]),
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    history = generator._load_history()

    assert len(history["records"]) == 1
    record = history["records"][0]
    assert record["text_signatures"] == ["archived-signature", "local-signature"]
    assert record["image_sha256"] == "local-image"
    assert record["bridge_sha256"] == generator._bridge_hash(bridge["hands"])


def test_archived_editions_seed_daily_text_and_bridge_uniqueness(tmp_path: Path) -> None:
    generator = DailyPuzzleContentGenerator(cache_dir=tmp_path, api_key="test")
    prior_day = date(2026, 12, 2)
    prior_edition = puzzle_page(prior_day, _offline_daily_content(prior_day))

    generator.seed_history(date(2026, 12, 3), [prior_edition])

    record = generator._load_history()["records"][0]
    assert record["date"] == prior_day.isoformat()
    assert record["text_signatures"]
    assert record["bridge_sha256"] == generator._bridge_hash(prior_edition["bridge"]["hands"])
    assert generator.used_bridge_deals(date(2026, 12, 3)) == {record["bridge_sha256"]}


def test_renders_newspaper_puzzle_page(tmp_path: Path) -> None:
    day = date(2026, 11, 30)
    page = puzzle_page(day, _offline_daily_content(day))
    page["sportzballz_pick"] = {
        "sport": "NBA",
        "selection": "CHI +136",
        "matchup": "Cleveland Cavaliers at Chicago Bulls",
        "game_time": "Mon, Nov 30 · 8:00 PM ET",
        "market": "Moneyline",
        "odds": "+136",
        "probability": 62.2,
        "expected_value_pct": 46.9,
        "source_url": "https://sportzballz.io/nba/",
        "edition_date": day.isoformat(),
    }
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
    assert 'id="astrology"' in html
    assert 'href="#astrology">Fortune Cookie</a>' in html
    assert '<h2 id="astrology-heading" class="section-heading">Fortune Cookie</h2>' in html
    assert "Pisces" in html
    assert "A new original strip every day" in html
    assert "Panel one" in html
    assert html.count('class="comic-panel"') == 3
    assert 'class="comic-speech-bubble"' not in html
    assert "comic-speaker" not in html
    assert "Pop: Panel two" not in html
    assert "Jo: Panel one" not in html
    assert "Pop &amp; Jo" in html
    assert 'id="sportzballz-pick"' in html
    assert "Sportzballz Pick of the Day" in html
    assert "NBA · CHI +136" in html
    assert "+46.9% estimated EV" in html
    assert 'class="comic-dialogue"' not in html
    assert "Daily Sports Page Staff" in html
    assert "Yesterday’s Answers" not in html
    assert 'id="scrambled-eggs"' in html
    assert "Scrambled Eggs" in html
    assert "A fresh fortune for every sign, written for today." not in html
    assert "astrology-intro" not in html
    assert 'data-jumble-action="check"' in html
    assert "Final clue:" in html
    assert '<svg xmlns="http://www.w3.org/2000/svg"' in html
    assert "chess-square" not in html
    assert 'class="crypto-word"' in html
    assert "crypto-space" not in html
    assert 'data-crypto-action="check"' in html
    assert 'href="/subscriber/current/puzzles/"' in html
    assert (tmp_path / "edition.json").exists()
