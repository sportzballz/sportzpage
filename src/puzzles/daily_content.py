from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import time
from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import httpx
from PIL import Image, ImageDraw, ImageFont

from src.puzzles.sports_quotes import daily_sports_quote

SIGNS = (
    "Aries",
    "Taurus",
    "Gemini",
    "Cancer",
    "Leo",
    "Virgo",
    "Libra",
    "Scorpio",
    "Sagittarius",
    "Capricorn",
    "Aquarius",
    "Pisces",
)

TEXT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "cryptogram": {
            "type": "object",
            "properties": {"quote": {"type": "string"}},
            "required": ["quote"],
            "additionalProperties": False,
        },
        "joke": {
            "type": "object",
            "properties": {
                "setup": {"type": "string"},
                "punchline": {"type": "string"},
            },
            "required": ["setup", "punchline"],
            "additionalProperties": False,
        },
        "astrology": {
            "type": "object",
            "properties": {sign.casefold(): {"type": "string"} for sign in SIGNS},
            "required": [sign.casefold() for sign in SIGNS],
            "additionalProperties": False,
        },
        "comic": {
            "type": "object",
            "properties": {
                "panels": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "scene": {"type": "string"},
                            "speaker": {"type": "string", "enum": ["Pop", "Jo"]},
                            "dialogue": {"type": "string"},
                        },
                        "required": ["scene", "speaker", "dialogue"],
                        "additionalProperties": False,
                    },
                    "minItems": 3,
                    "maxItems": 3,
                }
            },
            "required": ["panels"],
            "additionalProperties": False,
        },
    },
    "required": ["cryptogram", "joke", "astrology", "comic"],
    "additionalProperties": False,
}

REVIEW_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "approved": {"type": "boolean"},
        "issues": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
    },
    "required": ["approved", "issues"],
    "additionalProperties": False,
}

ART_REVIEW_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "approved": {"type": "boolean"},
        "issues": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
    },
    "required": ["approved", "issues"],
    "additionalProperties": False,
}

CONTENT_VERSION = 8
logger = logging.getLogger(__name__)


class DailyContentError(RuntimeError):
    """A fresh, complete Puzzle page could not be generated for its edition date."""


class DailyPuzzleContentGenerator:
    """Generate, validate, and cache the original daily FUN! content and comic art."""

    def __init__(
        self,
        *,
        cache_dir: Path | None = None,
        api_key: str | None = None,
        text_model: str | None = None,
        image_model: str | None = None,
        retry_art_until_approved: bool = False,
        require_prepared_art: bool = False,
        client: httpx.Client | None = None,
    ) -> None:
        self._cache_dir = cache_dir or Path(
            os.getenv("PUZZLE_CONTENT_CACHE", "build/ai-cache/puzzle-daily")
        )
        self._api_key = api_key or os.getenv("OPENAI_API_KEY")
        self._text_model = text_model or os.getenv("AI_MODEL", "gpt-6.1-terra")
        self._image_model = image_model or os.getenv(
            "PUZZLE_IMAGE_MODEL", "gpt-image-2.6-sunburst"
        )
        self._retry_art_until_approved = retry_art_until_approved
        self._require_prepared_art = require_prepared_art
        self._client = client or httpx.Client(timeout=240.0)
        self._owns_client = client is None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def load_cached(self, day: date) -> dict[str, Any] | None:
        path = self._content_path(day)
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def used_bridge_deals(
        self, day: date, previous_edition: dict[str, Any] | None = None
    ) -> set[str]:
        history = self._load_history()
        used = {
            str(record["bridge_sha256"])
            for record in history.get("records", [])
            if record.get("date") != day.isoformat() and record.get("bridge_sha256")
        }
        previous_date = str((previous_edition or {}).get("edition_date", ""))[:10]
        if previous_edition and previous_date != day.isoformat():
            bridge = previous_edition.get("bridge") or {}
            hands = bridge.get("hands")
            if hands:
                used.add(self._bridge_hash(hands))
        return used

    def seed_history(self, day: date, editions: list[dict[str, Any]]) -> None:
        history = self._load_history()
        records = {record["date"]: record for record in history.get("records", [])}
        changed = False
        for edition in editions:
            try:
                edition_date = date.fromisoformat(str(edition["edition_date"])[:10])
            except (KeyError, ValueError):
                continue
            if edition_date >= day:
                continue
            new_record = self._record_for_previous(edition_date, edition)
            old_record = records.get(edition_date.isoformat(), {})
            new_record["text_signatures"] = sorted(
                set(new_record.get("text_signatures", []))
                | set(old_record.get("text_signatures", []))
            )
            for key in ("bridge_sha256", "image_sha256"):
                if old_record.get(key):
                    new_record[key] = old_record[key]
            new_record["image_sha256s"] = sorted(
                set(new_record.get("image_sha256s", []))
                | set(old_record.get("image_sha256s", []))
                | ({old_record["image_sha256"]} if old_record.get("image_sha256") else set())
            )
            if new_record != old_record:
                records[edition_date.isoformat()] = new_record
                changed = True
        if changed:
            history["records"] = [records[key] for key in sorted(records)]
            self._atomic_json(self._history_path(), history)

    def record_bridge_deal(self, day: date, hands: dict[str, Any]) -> None:
        history = self._load_history()
        records = history.setdefault("records", [])
        record = next((item for item in records if item.get("date") == day.isoformat()), None)
        if record is None:
            record = {"date": day.isoformat()}
            records.append(record)
        record["bridge_sha256"] = self._bridge_hash(hands)
        self._atomic_json(self._history_path(), history)

    @staticmethod
    def _bridge_hash(hands: dict[str, Any]) -> str:
        normalized = json.dumps(hands, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    def generate(
        self,
        day: date,
        *,
        previous_edition: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], Path]:
        content_path = self._content_path(day)
        image_path = self._image_path(day)
        cached = self.load_cached(day)
        if self._require_prepared_art and (
            cached is None or cached.get("content_version") != CONTENT_VERSION
        ):
            raise DailyContentError(
                f"Approved FUN! content artifact for {day} is missing or incompatible"
            )
        if cached is not None and cached.get("content_version") == CONTENT_VERSION:
            self._validate_content(cached)
            if not image_path.is_file():
                if self._require_prepared_art:
                    raise DailyContentError(f"Approved comic art artifact for {day} is missing")
                image = self._generate_unique_image(
                    day, cached, retry_until_approved=self._retry_art_until_approved
                )
                self._atomic_write(image_path, image)
            self._record(day, cached, image_path.read_bytes())
            return cached, image_path

        # If an hourly retry runs after today's edition went live but its Actions
        # cache was unavailable, rebuild the local cache from that exact edition.
        # This keeps the day stable instead of charging for/regenerating new copy.
        published_date = str((previous_edition or {}).get("edition_date", ""))[:10]
        if (
            previous_edition
            and published_date == day.isoformat()
            and previous_edition.get("content_version") == CONTENT_VERSION
        ):
            published = self._content_from_edition(previous_edition)
            if published is not None:
                self._validate_content(published)
                image_url = str(previous_edition.get("comic", {}).get("image", ""))
                if not image_url:
                    raise DailyContentError("Today's published comic image URL is missing")
                url = urljoin("https://thedailysportspage.com", image_url)
                response = self._client.get(url)
                response.raise_for_status()
                image = response.content
                self._atomic_write(image_path, image)
                published["edition_date"] = day.isoformat()
                self._atomic_json(content_path, published)
                self._record(day, published, image)
                return published, image_path

        # A one-version migration is used for rendering-only changes such as the
        # dialogue compositor. Keep today's already-published words and refresh
        # only the artwork, rather than generating a second edition for the date.
        if (
            previous_edition
            and published_date == day.isoformat()
            and previous_edition.get("content_version") == CONTENT_VERSION - 1
        ):
            published = self._content_from_edition(previous_edition)
            if published is not None:
                self._validate_content(published)
                published["edition_date"] = day.isoformat()
                published["content_version"] = CONTENT_VERSION
                image = self._generate_unique_image(
                    day,
                    published,
                    history=self._load_history(),
                    retry_until_approved=self._retry_art_until_approved,
                )
                self._atomic_write(image_path, image)
                self._atomic_json(content_path, published)
                self._record(day, published, image)
                return published, image_path

        if not self._api_key:
            raise DailyContentError(
                "OPENAI_API_KEY is required; refusing to publish stale FUN! content"
            )

        history = self._load_history()
        if previous_edition and previous_edition.get("edition_date"):
            try:
                previous_day = date.fromisoformat(str(previous_edition["edition_date"])[:10])
            except ValueError:
                previous_day = None
            if previous_day and previous_day < day:
                previous_record = self._record_for_previous(previous_day, previous_edition)
                existing_record = next(
                    (
                        record
                        for record in history.get("records", [])
                        if record.get("date") == previous_day.isoformat()
                    ),
                    {},
                )
                previous_record["text_signatures"] = sorted(
                    set(previous_record.get("text_signatures", []))
                    | set(existing_record.get("text_signatures", []))
                )
                for key in ("bridge_sha256", "image_sha256"):
                    if existing_record.get(key):
                        previous_record[key] = existing_record[key]
                previous_record["image_sha256s"] = sorted(
                    set(previous_record.get("image_sha256s", []))
                    | set(existing_record.get("image_sha256s", []))
                    | (
                        {existing_record["image_sha256"]}
                        if existing_record.get("image_sha256")
                        else set()
                    )
                )
                history["records"] = [
                    record
                    for record in history.get("records", [])
                    if record.get("date") != previous_day.isoformat()
                ]
                history["records"].append(previous_record)

        content = self._generate_unique_text(day, history)
        content["edition_date"] = day.isoformat()
        content["content_version"] = CONTENT_VERSION
        image = self._generate_unique_image(
            day,
            content,
            history=history,
            retry_until_approved=self._retry_art_until_approved,
        )
        self._atomic_write(image_path, image)
        self._atomic_json(content_path, content)
        self._record(day, content, image)
        return content, image_path

    @staticmethod
    def _content_from_edition(edition: dict[str, Any]) -> dict[str, Any] | None:
        try:
            cryptogram = edition["cryptogram"]
            comic = edition["comic"]
            content = {
                "edition_date": str(edition["edition_date"])[:10],
                "content_version": edition.get("content_version"),
                "cryptogram": {
                    "quote": str(cryptogram["answer"]),
                    "attribution": str(cryptogram.get("attribution", "Daily Sports Page Staff")),
                },
                "joke": {
                    "setup": str(edition["joke"]["setup"]),
                    "punchline": str(edition["joke"]["punchline"]),
                },
                "astrology": {
                    sign.casefold(): str(edition["astrology"][sign]) for sign in SIGNS
                },
                "comic": {"panels": comic["panels"]},
            }
            if not comic.get("original"):
                return None
            return content
        except (KeyError, TypeError):
            return None

    def _generate_unique_text(self, day: date, history: dict[str, Any]) -> dict[str, Any]:
        signatures = self._historical_text_signatures(history)
        previous_drafts = self._recent_drafts(day, history)
        last_collision = ""
        attempt = 0
        while self._retry_art_until_approved or attempt < 3:
            attempt += 1
            try:
                content = self._request_text(day, previous_drafts, last_collision)
                self._validate_content(content)
                candidates = self._text_signatures(content)
                collision = next((value for value in candidates if value in signatures), None)
                if collision is not None or len(set(candidates)) != len(candidates):
                    failure = "This draft repeated prior content: " + self._collision_text(
                        content, collision
                    )
                    api_failure = False
                else:
                    review = self._review_text(content)
                    if review["approved"]:
                        # The cryptogram is editorially sourced, not invented by the model.
                        content["cryptogram"] = daily_sports_quote(day, used_signatures=signatures)
                        return content
                    failure = "Copy desk rejected this draft. Fix these issues: " + "; ".join(
                        review["issues"]
                    )
                    api_failure = False
            except httpx.HTTPStatusError as exc:
                retryable = exc.response.status_code == 429 or exc.response.status_code >= 500
                if not self._retry_art_until_approved or not retryable:
                    raise
                failure = (
                    f"OpenAI temporarily returned HTTP {exc.response.status_code}; "
                    "write a fresh draft when the service is available."
                )
                api_failure = True
            except httpx.TransportError as exc:
                if not self._retry_art_until_approved:
                    raise
                failure = f"Temporary OpenAI connection failure: {exc}"
                api_failure = True
            except DailyContentError as exc:
                if (
                    not self._retry_art_until_approved
                    or "OPENAI_API_KEY is required" in str(exc)
                ):
                    raise
                failure = f"The draft needs to be regenerated: {exc}"
                api_failure = False

            last_collision = failure
            previous_drafts = previous_drafts[-5:]
            if self._retry_art_until_approved:
                delay = (
                    min(15 * (2 ** min(attempt - 1, 4)), 300)
                    if api_failure
                    else min(attempt * 2, 30)
                )
                logger.warning(
                    "Daily FUN! text attempt %s needs another try: %s; retrying in %s seconds",
                    attempt,
                    failure,
                    delay,
                )
                time.sleep(delay)
        raise DailyContentError(
            f"Could not create coherent, non-repeating daily puzzle content for {day} "
            f"after {attempt} attempts"
        )

    def _review_text(self, content: dict[str, Any]) -> dict[str, Any]:
        prompt = f"""Copy desk review: assess the joke and Sportzballz comic in this daily edition.
Approve only if the joke has a natural, immediately understandable setup and genuinely funny
punchline, not merely a motivational or sentimental statement; the comic is one continuous
three-panel story with a clear comic setup, escalation, and a funny payoff that is caused by the
events in panels 1 and 2; each panel has exactly one named speaker and one short line of dialogue;
every line fits its depicted scene; and the humor
is clean and original. The comic premise must not depend on a baseball, other ball, bat, glove, or
equipment; use fan, scoreboard, seating, ticket, or concession situations. Reject forced
puns, generic pep talks, random topic changes, abstract exposition, disconnected panel gags,
unclear references, non-sequitur endings, unexplained prizes, or outcomes that do not follow from
the setup. Test whether a reader can explain the gag's cause and payoff in one simple sentence; if
not, reject it. Be strict. Return
concise actionable issues when rejecting. Review only these fields:
{json.dumps({'joke': content['joke'], 'comic': content['comic']}, ensure_ascii=False)}
"""
        response = self._client.post(
            "https://api.openai.com/v1/responses",
            headers={"Authorization": f"Bearer {self._api_key}"},
            json={
                "model": self._text_model,
                "input": prompt,
                "text": {
                    "format": {
                        "type": "json_schema",
                        "name": "tdsp_copy_desk_review",
                        "strict": True,
                        "schema": REVIEW_SCHEMA,
                    }
                },
            },
        )
        response.raise_for_status()
        payload = response.json()
        for item in payload.get("output", []):
            for result in item.get("content", []):
                if result.get("type") == "output_text" and result.get("text"):
                    try:
                        return json.loads(str(result["text"]))
                    except json.JSONDecodeError as exc:
                        raise DailyContentError("Copy desk returned invalid review JSON") from exc
        raise DailyContentError("Copy desk response did not contain a review")

    def _request_text(
        self, day: date, previous_drafts: list[str], collision_note: str
    ) -> dict[str, Any]:
        if not self._api_key:
            raise DailyContentError("OPENAI_API_KEY is required to generate daily FUN! content")
        prior = "\n".join(f"- {item}" for item in previous_drafts) or "(none supplied)"
        prompt = f"""Create brand-new original FUN! content for The Daily Sports Page,
edition date {day.isoformat()}.
Every item must be newly written for this date and must not repeat or closely paraphrase prior
editions. Return exactly: one short original cryptogram quote (8–18 words), one clean all-ages
joke (setup and punchline), one distinct 1–2 sentence horoscope for each of the twelve signs,
and a three-panel Sportzballz comic script. Make both the joke and comic actually funny: favor a
specific, familiar sports situation, a clear comic surprise, and a punchline that makes sense on
first read. Do not substitute a moral, pep talk, or sentimental slogan for a punchline. The joke
must have a direct setup-to-punchline connection; avoid forced puns or wordplay needing explanation.
Every comic must tell one self-contained comedic story: panel 1 establishes a concrete visible
sports moment and comic problem; panel 2 escalates that same situation; panel 3 delivers a short,
funny payoff resolving the original setup. Keep dialogue natural, brief, and unmistakably linked
to each scene. Do not base the gag on hitting, catching, or throwing; avoid mentioning balls, bats,
or gloves in dialogue or scene descriptions. Prefer a simple fan, scoreboard, ticket, or
concession situation that can be understood at a glance. Keep poses and props simple: do not use
gags that depend on hands being trapped, pinned, hidden, or precisely touching a seat or another
small object; avoid complicated hand-to-object contact and characters passing objects between
panels. Each event in panel 2 and panel 3 must be a plausible direct continuation of the prior
panel, and the last line must make the original setup funny; do not introduce an unexplained
reward, object, or new character to force the ending. Each panel must have exactly one speaker
(Pop or Jo) and one spoken line of
at most 16 words; do not put multiple speakers or dialogue lines in one panel. Place the speaker
clearly in view, with their mouth visible and room above them for a speech balloon. Avoid abstract
exposition, unexplained terms, generic slogans, random topic shifts, and disconnected panel gags.
Each panel needs a concise visual scene and dialogue; use recurring
characters Pop (a kindly older baseball fan with glasses and a cap) and Jo (his granddaughter),
with a light newspaper-and-sports sensibility. Do not use
real team logos, famous characters, named cartoonists, or imitations of existing comic strips.
For the illustration, choose a stadium-fan or scoreboard gag that does not require any ball or bat.
Keep all writing original; no quotations or sourced jokes.

Astrology is for entertainment only: make it playful and reflective, not factual prediction or
advice about health, money, legal matters, or major life decisions. Keep each horoscope fresh,
specific to its sign's voice, and different from the other signs.

Avoid these recent daily items:
{prior}

{collision_note}
"""
        response = self._client.post(
            "https://api.openai.com/v1/responses",
            headers={"Authorization": f"Bearer {self._api_key}"},
            json={
                "model": self._text_model,
                "input": prompt,
                "text": {
                    "format": {
                        "type": "json_schema",
                        "name": "tdsp_daily_fun_content",
                        "strict": True,
                        "schema": TEXT_SCHEMA,
                    }
                },
            },
        )
        response.raise_for_status()
        payload = response.json()
        for item in payload.get("output", []):
            for content in item.get("content", []):
                if content.get("type") == "output_text" and content.get("text"):
                    try:
                        return json.loads(str(content["text"]))
                    except json.JSONDecodeError as exc:
                        raise DailyContentError(
                            "OpenAI returned invalid daily content JSON"
                        ) from exc
        raise DailyContentError("OpenAI response did not contain daily content")

    def _generate_unique_image(
        self,
        day: date,
        content: dict[str, Any],
        *,
        history: dict[str, Any] | None = None,
        retry_until_approved: bool = False,
    ) -> bytes:
        history = history if history is not None else self._load_history()
        previous_images = {
            image_hash
            for record in history.get("records", [])
            for image_hash in ([record.get("image_sha256")] + record.get("image_sha256s", []))
            if image_hash
        }
        base_prompt = self._image_prompt(content)
        revision_notes: list[str] = []
        attempt = 0
        while retry_until_approved or attempt < 3:
            attempt += 1
            prompt = base_prompt
            if revision_notes:
                prompt += (
                    " Correct these art-review issues in a fresh composition: "
                    + "; ".join(revision_notes)
                )
            try:
                generated_art = self._request_image(prompt)
                image = self._composite_dialogue(generated_art, content)
                digest = hashlib.sha256(image).hexdigest()
                if digest in previous_images:
                    issues = ["The generated artwork duplicates an earlier comic image."]
                else:
                    review = self._review_image(image, content)
                    if review["approved"]:
                        logger.info("Art reviewer approved the comic on attempt %s", attempt)
                        return image
                    issues = review["issues"]
            except (httpx.HTTPError, DailyContentError) as exc:
                if not retry_until_approved:
                    raise
                issues = [f"Art generation or review request failed: {exc}"]

            logger.warning("Art reviewer rejected attempt %s: %s", attempt, "; ".join(issues))
            revision_notes = (revision_notes + issues)[-3:]
            if retry_until_approved:
                time.sleep(min(attempt * 2, 30))
        raise DailyContentError(
            f"Could not create original Sportzballz art for {day} after 3 attempts"
        )

    def _request_image(self, prompt: str) -> bytes:
        if not self._api_key:
            raise DailyContentError(
                "OPENAI_API_KEY is required to generate daily Sportzballz artwork"
            )
        response = self._client.post(
            "https://api.openai.com/v1/images/generations",
            headers={"Authorization": f"Bearer {self._api_key}"},
            json={
                "model": self._image_model,
                "prompt": prompt,
                "size": "1536x1024",
                "quality": "medium",
                "output_format": "png",
                "n": 1,
            },
        )
        response.raise_for_status()
        data = response.json().get("data", [])
        if not data or not data[0].get("b64_json"):
            raise DailyContentError("Image generation returned no comic artwork")
        try:
            return base64.b64decode(data[0]["b64_json"], validate=True)
        except (ValueError, TypeError) as exc:
            raise DailyContentError("Image generation returned invalid base64 artwork") from exc

    def _review_image(self, image: bytes, content: dict[str, Any]) -> dict[str, Any]:
        plan = "\n".join(
            f"Panel {index}: {panel['speaker']} says {panel['dialogue']!r}. Scene: {panel['scene']}"
            for index, panel in enumerate(content["comic"]["panels"], start=1)
        )
        image_data = base64.b64encode(image).decode("ascii")
        prompt = f"""Visual art review: inspect this final three-panel Sportzballz image. The exact
script dialogue and variable-sized speech balloons have already been typeset into the image by
code after the art was generated. The words are supposed to be visible inside the balloons. Do not
reject or suggest changes to the wording or lettering; judge only whether the letters are legible
and fit inside their bubbles without clipping.
Reject only material defects: any ball or bat, severe anatomy artifacts that make a character or
action visibly broken, missing/extra body parts, or a continuity error that makes the depicted gag
hard to understand. Each panel's speaker should be visible, and the balloon tail should clearly
identify that speaker. It need not physically touch the speaker's mouth or head; do not reject a
minor gap or imprecise tail endpoint if the speaker is unambiguous. Likewise, do not reject harmless
stylization or small drawing imperfections. Do not approve merely because the art style is
attractive. Return concise, specific, fixable issues only when a material defect is present.
Panel-by-panel scene and speaker plan:
{plan}
"""
        response = self._client.post(
            "https://api.openai.com/v1/responses",
            headers={"Authorization": f"Bearer {self._api_key}"},
            json={
                "model": self._text_model,
                "input": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "input_text", "text": prompt},
                            {
                                "type": "input_image",
                                "image_url": f"data:image/png;base64,{image_data}",
                            },
                        ],
                    }
                ],
                "text": {
                    "format": {
                        "type": "json_schema",
                        "name": "tdsp_comic_art_review",
                        "strict": True,
                        "schema": ART_REVIEW_SCHEMA,
                    }
                },
            },
        )
        response.raise_for_status()
        payload = response.json()
        for item in payload.get("output", []):
            for result in item.get("content", []):
                if result.get("type") == "output_text" and result.get("text"):
                    try:
                        return json.loads(str(result["text"]))
                    except json.JSONDecodeError as exc:
                        raise DailyContentError("Visual art review returned invalid JSON") from exc
        raise DailyContentError("Visual art review did not return a result")

    @staticmethod
    def _image_prompt(content: dict[str, Any]) -> str:
        scenes = "\n".join(
            f"Panel {index}: {panel['scene']} Visible speaker: {panel['speaker']}."
            for index, panel in enumerate(content["comic"]["panels"], start=1)
        )
        return f"""Create an original, wide horizontal three-panel newspaper comic
illustration for Sportzballz.
This is a new installment dated {content["edition_date"]}. Draw the same fictional recurring
characters in all panels: Pop, a kindly older baseball fan with round glasses, white mustache,
navy cap, and red-brown sweater vest; and Jo, his curious granddaughter with a ponytail and a
cream-and-navy shirt. Warm hand-inked newspaper cartoon, expressive faces, subtle paper grain,
muted cream, navy, brick red and golden yellow. Make each panel depict its corresponding scene:
{scenes}

Use three clearly separated panels in left-to-right order. Draw NO speech balloons; speech bubbles
and their exact dialogue will be added to the final art in a later typesetting step. Fill each panel
with its stadium scene; do not leave a large empty sky or blank upper half. Keep only the top quarter
relatively uncluttered for a variable-sized dialogue bubble. Place speakers' faces around 38% of the
panel height, just below that area. Put Pop toward the left side and Jo toward the right side when
present. Keep character poses and props simple; avoid hand traps, hands under seats, or gags
dependent on precise hand-to-object contact. Show baseball through stadium setting, scoreboard,
fans, or concessions only.
Do not draw any baseball, other ball, bat, glove, or other sports equipment. Show only the action
described in that panel. No speech balloons, lettering, words, numbers, logos, watermark, or
readable print. Keep the characters consistent; do not copy prior strip compositions.
"""

    @staticmethod
    def _comic_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        candidates = (
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSerif-Regular.ttf",
            "/System/Library/Fonts/Supplemental/Georgia.ttf",
            "/Library/Fonts/Georgia.ttf",
        )
        for candidate in candidates:
            if Path(candidate).is_file():
                return ImageFont.truetype(candidate, size=size)
        return ImageFont.load_default(size=size)

    @staticmethod
    def _wrap_dialogue(
        draw: ImageDraw.ImageDraw,
        text: str,
        font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
        max_width: int,
    ) -> list[str]:
        lines: list[str] = []
        current = ""
        for word in text.split():
            candidate = f"{current} {word}".strip()
            if draw.textbbox((0, 0), candidate, font=font)[2] <= max_width:
                current = candidate
                continue
            if current:
                lines.append(current)
            current = ""
            fragment = ""
            for character in word:
                fragment_width = draw.textbbox((0, 0), fragment + character, font=font)[2]
                if fragment_width > max_width and fragment:
                    lines.append(fragment)
                    fragment = character
                else:
                    fragment += character
            current = fragment
        if current:
            lines.append(current)
        return lines or [""]

    @classmethod
    def _composite_dialogue(cls, artwork: bytes, content: dict[str, Any]) -> bytes:
        """Typeset exact dialogue in fit-to-copy speech bubbles, baked into the PNG."""
        try:
            with Image.open(BytesIO(artwork)) as source:
                image = source.convert("RGB")
        except (OSError, ValueError) as exc:
            raise DailyContentError("Generated comic art is not a readable image") from exc

        if image.width < 3 or image.height < 1:
            raise DailyContentError("Generated comic art is too small for three panels")
        draw = ImageDraw.Draw(image)
        ink = (43, 37, 31)
        paper = (255, 252, 242)
        panel_width = image.width / 3

        for index, panel in enumerate(content["comic"]["panels"]):
            panel_left = round(index * panel_width)
            panel_right = round((index + 1) * panel_width)
            width = panel_right - panel_left
            height = image.height
            padding_x = max(16, round(width * 0.055))
            padding_y = max(12, round(width * 0.035))
            max_bubble_width = round(width * 0.92)
            max_text_width = max_bubble_width - padding_x * 2
            max_bubble_height = round(height * 0.48)
            tail_depth = max(30, round(height * 0.10))
            text = str(panel["dialogue"]).strip()

            layout: tuple[
                ImageFont.FreeTypeFont | ImageFont.ImageFont,
                int,
                list[str],
                int,
                int,
            ] | None = None
            font_sizes = range(
                max(22, round(width * 0.075)),
                max(17, round(width * 0.04)) - 1,
                -2,
            )
            for font_size in font_sizes:
                font = cls._comic_font(font_size)
                lines = cls._wrap_dialogue(draw, text, font, max_text_width)
                text_bbox = draw.multiline_textbbox(
                    (0, 0),
                    "\n".join(lines),
                    font=font,
                    spacing=max(3, font_size // 5),
                    align="center",
                )
                text_width = text_bbox[2] - text_bbox[0]
                text_height = text_bbox[3] - text_bbox[1]
                bubble_width = min(
                    max_bubble_width,
                    max(round(width * 0.34), text_width + padding_x * 2),
                )
                bubble_height = text_height + padding_y * 2 + tail_depth
                if bubble_height <= max_bubble_height:
                    layout = (font, font_size, lines, bubble_width, bubble_height)
                    break
            if layout is None:
                font = cls._comic_font(18)
                lines = cls._wrap_dialogue(draw, text, font, max_text_width)
                text_bbox = draw.multiline_textbbox(
                    (0, 0), "\n".join(lines), font=font, align="center"
                )
                bubble_width = min(
                    max_bubble_width,
                    max(round(width * 0.34), text_bbox[2] + padding_x * 2),
                )
                bubble_height = text_bbox[3] - text_bbox[1] + padding_y * 2 + tail_depth
                layout = (font, 18, lines, bubble_width, bubble_height)

            font, font_size, lines, bubble_width, bubble_height = layout
            text_bbox = draw.multiline_textbbox(
                (0, 0),
                "\n".join(lines),
                font=font,
                spacing=max(3, font_size // 5),
                align="center",
            )
            text_height = text_bbox[3] - text_bbox[1]
            box_height = text_height + padding_y * 2
            bubble_top = round(height * 0.025)
            bubble_bottom = bubble_top + box_height
            bubble_left = round((panel_left + panel_right - bubble_width) / 2)
            bubble_right = bubble_left + bubble_width
            speaker = str(panel.get("speaker", "Pop"))
            speaker_left = speaker == "Pop"
            tail_base = bubble_left + round(bubble_width * (0.28 if speaker_left else 0.72))
            tail_tip = panel_left + round(width * (0.20 if speaker_left else 0.80))
            draw.polygon(
                [(tail_base - 18, bubble_bottom - 2), (tail_base + 18, bubble_bottom - 2),
                 (tail_tip, bubble_bottom + tail_depth)],
                fill=paper,
                outline=ink,
            )
            draw.rounded_rectangle(
                (bubble_left, bubble_top, bubble_right, bubble_bottom),
                radius=max(14, round(width * 0.035)),
                fill=paper,
                outline=ink,
                width=max(2, round(width * 0.005)),
            )
            draw.multiline_text(
                ((bubble_left + bubble_right) / 2, (bubble_top + bubble_bottom) / 2),
                "\n".join(lines),
                font=font,
                fill=ink,
                spacing=max(3, font_size // 5),
                align="center",
                anchor="mm",
            )

        result = BytesIO()
        image.save(result, format="PNG", optimize=True)
        return result.getvalue()

    def _load_history(self) -> dict[str, Any]:
        records: dict[str, dict[str, Any]] = {}
        for path in (self._history_path(), self._archive_history_path()):
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(value, dict):
                continue
            for source in value.get("records", []):
                record_date = str(source.get("date", ""))
                if not record_date:
                    continue
                target = records.setdefault(record_date, {"date": record_date})
                target["text_signatures"] = sorted(
                    set(target.get("text_signatures", []))
                    | set(source.get("text_signatures", []))
                )
                for key in ("image_sha256", "bridge_sha256"):
                    if source.get(key):
                        target[key] = source[key]
                target["image_sha256s"] = sorted(
                    set(target.get("image_sha256s", []))
                    | set(source.get("image_sha256s", []))
                )
        return {"records": [records[key] for key in sorted(records)]}

    def _record(self, day: date, content: dict[str, Any], image: bytes) -> None:
        history = self._load_history()
        old = next(
            (
                record
                for record in history.get("records", [])
                if record.get("date") == day.isoformat()
            ),
            {},
        )
        image_hash = hashlib.sha256(image).hexdigest()
        image_hashes = set(old.get("image_sha256s", []))
        if old.get("image_sha256"):
            image_hashes.add(old["image_sha256"])
        image_hashes.add(image_hash)
        records = [
            record
            for record in history.get("records", [])
            if record.get("date") != day.isoformat()
        ]
        records.append(
            {
                "date": day.isoformat(),
                "text_signatures": sorted(
                    set(self._text_signatures(content)) | set(old.get("text_signatures", []))
                ),
                "image_sha256": image_hash,
                "image_sha256s": sorted(image_hashes),
            }
        )
        self._atomic_json(self._history_path(), {"records": records})

    def _recent_drafts(self, day: date, history: dict[str, Any]) -> list[str]:
        drafts: list[str] = []
        for record in sorted(history.get("records", []), key=lambda item: item.get("date", ""))[
            -14:
        ]:
            if record.get("date") == day.isoformat():
                continue
            cached = self.load_cached(date.fromisoformat(record["date"]))
            if cached:
                drafts.extend(self._summarize_content(cached))
        return drafts[-56:]

    @classmethod
    def _historical_text_signatures(cls, history: dict[str, Any]) -> set[str]:
        signatures = {
            signature
            for record in history.get("records", [])
            for signature in record.get("text_signatures", [])
        }
        signatures.update(cls._legacy_signatures())
        return signatures

    @staticmethod
    def _legacy_signatures() -> set[str]:
        signatures: set[str] = set()
        joke_path = Path(__file__).resolve().parents[2] / "data" / "puzzles" / "jokes.json"
        try:
            jokes = json.loads(joke_path.read_text(encoding="utf-8")).get("jokes", [])
        except (OSError, json.JSONDecodeError):
            jokes = []
        for joke in jokes:
            for key in ("setup", "punchline"):
                if joke.get(key):
                    signatures.update(DailyPuzzleContentGenerator._hash_text("joke", joke[key]))
            signatures.update(
                DailyPuzzleContentGenerator._hash_text(
                    "joke", str(joke.get("setup", "")) + " " + str(joke.get("punchline", ""))
                )
            )
        for phrase in (
            "A good box score tells the story before the first cup of coffee is gone.",
            "The longest season is measured one morning paper at a time.",
            "Yesterday's numbers become today's arguments around the breakfast table.",
            "Every game leaves behind a story hidden in the scorebook.",
            "A quiet morning and a crowded sports page make excellent company.",
            "The standings remember every victory, but fans remember how it felt.",
            "There is always another game, another inning and another edition.",
        ):
            signatures.update(DailyPuzzleContentGenerator._hash_text("cryptogram", phrase))
        for dialogue in (
            "How's your team doing, Pop? Down by three. That's yesterday's score! "
            "I'm still emotionally processing it.",
        ):
            signatures.update(DailyPuzzleContentGenerator._hash_text("comic", dialogue))
        return signatures

    @classmethod
    def _text_signatures(cls, content: dict[str, Any]) -> list[str]:
        values: list[tuple[str, str]] = []
        values.append(("cryptogram", str(content["cryptogram"]["quote"])))
        values.append(("joke", str(content["joke"]["setup"])))
        values.append(("joke", str(content["joke"]["punchline"])))
        values.append(
            ("joke", str(content["joke"]["setup"]) + " " + str(content["joke"]["punchline"]))
        )
        values.extend(("astrology", str(content["astrology"][sign.casefold()])) for sign in SIGNS)
        values.append(
            (
                "comic",
                " ".join(
                    f"{panel.get('speaker', '')} {panel['scene']} {panel['dialogue']}"
                    for panel in content["comic"]["panels"]
                ),
            )
        )
        return [
            signature for category, value in values for signature in cls._hash_text(category, value)
        ]

    @staticmethod
    def _hash_text(category: str, value: str) -> set[str]:
        normalized = re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()
        if not normalized:
            return set()
        return {f"{category}:{hashlib.sha256(normalized.encode('utf-8')).hexdigest()}"}

    @staticmethod
    def _summarize_content(content: dict[str, Any]) -> list[str]:
        return [
            str(content["cryptogram"]["quote"]),
            str(content["joke"]["setup"]) + " / " + str(content["joke"]["punchline"]),
            *[str(content["astrology"][sign.casefold()]) for sign in SIGNS],
            *[
                f"{panel.get('speaker', '')} {panel['scene']} {panel['dialogue']}"
                for panel in content["comic"]["panels"]
            ],
        ]

    @staticmethod
    def _collision_text(content: dict[str, Any], _signature: str | None) -> str:
        return " | ".join(DailyPuzzleContentGenerator._summarize_content(content))

    @staticmethod
    def _validate_content(content: dict[str, Any]) -> None:
        try:
            quote = str(content["cryptogram"]["quote"]).strip()
            setup = str(content["joke"]["setup"]).strip()
            punchline = str(content["joke"]["punchline"]).strip()
            astrology = content["astrology"]
            panels = content["comic"]["panels"]
        except (KeyError, TypeError) as exc:
            raise DailyContentError("Daily content is missing a required section") from exc
        if not 8 <= len(quote.split()) <= 18:
            raise DailyContentError("Cryptogram quote must contain 8 to 18 words")
        if not setup or len(setup.split()) > 30 or not punchline or len(punchline.split()) > 24:
            raise DailyContentError("Daily joke is empty or too long")
        for sign in SIGNS:
            words = str(astrology.get(sign.casefold(), "")).split()
            if not 8 <= len(words) <= 42:
                raise DailyContentError(f"{sign} horoscope must contain 8 to 42 words")
        if len(panels) != 3:
            raise DailyContentError("Sportzballz must contain exactly three comic panels")
        for panel in panels:
            if len(str(panel.get("scene", "")).split()) < 3:
                raise DailyContentError("Each comic panel needs a visual scene")
            dialogue = str(panel.get("dialogue", "")).strip()
            if panel.get("speaker") not in {"Pop", "Jo"}:
                raise DailyContentError("Each comic panel must identify Pop or Jo as its speaker")
            if not dialogue or len(dialogue.split()) > 16 or "\n" in dialogue:
                raise DailyContentError("Each comic panel needs one short line of dialogue")

    def _record_for_previous(self, previous_day: date, edition: dict[str, Any]) -> dict[str, Any]:
        signatures: list[str] = []
        try:
            quote = edition["cryptogram"].get("answer") or edition["cryptogram"].get("quote")
            if quote:
                signatures.extend(self._hash_text("cryptogram", str(quote)))
        except (KeyError, TypeError):
            pass
        try:
            joke = edition["joke"]
            setup = str(joke.get("setup", ""))
            punchline = str(joke.get("punchline", ""))
            signatures.extend(self._hash_text("joke", setup))
            signatures.extend(self._hash_text("joke", punchline))
            signatures.extend(self._hash_text("joke", setup + " " + punchline))
        except (KeyError, TypeError):
            pass
        for horoscope in (edition.get("astrology") or {}).values():
            signatures.extend(self._hash_text("astrology", str(horoscope)))
        comic = edition.get("comic") or {}
        if comic.get("panels"):
            comic_text = " ".join(
                f"{panel.get('scene', '')} {panel.get('dialogue', '')}" for panel in comic["panels"]
            )
        else:
            comic_text = str(comic.get("caption", ""))
        signatures.extend(self._hash_text("comic", comic_text))
        record = {"date": previous_day.isoformat(), "text_signatures": signatures}
        hands = (edition.get("bridge") or {}).get("hands")
        if hands:
            record["bridge_sha256"] = self._bridge_hash(hands)
        return record

    def _content_path(self, day: date) -> Path:
        return self._cache_dir / f"{day.isoformat()}.json"

    def _image_path(self, day: date) -> Path:
        return self._cache_dir / f"sportzballz-{day.isoformat()}.png"

    def _history_path(self) -> Path:
        return self._cache_dir / "history.json"

    def _archive_history_path(self) -> Path:
        return self._cache_dir / "history-archive.json"

    @staticmethod
    def _atomic_write(path: Path, content: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_bytes(content)
        temporary.replace(path)

    @classmethod
    def _atomic_json(cls, path: Path, value: dict[str, Any]) -> None:
        cls._atomic_write(path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode())
