from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import httpx

OUTPUT = Path("data/puzzles/jokes.json")
BATCHES = 5
JOKES_PER_BATCH = 73


def _response_text(payload: dict[str, Any]) -> str:
    for item in payload.get("output", []):
        for content in item.get("content", []):
            if content.get("type") == "output_text" and content.get("text"):
                return str(content["text"])
    raise ValueError("OpenAI response did not contain output text")


def _normalized(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def _generate_batch(
    client: httpx.Client,
    api_key: str,
    prior_setups: list[str],
    batch: int,
) -> list[dict[str, str]]:
    joke_schema = {
        "type": "object",
        "properties": {
            "setup": {"type": "string"},
            "punchline": {"type": "string"},
        },
        "required": ["setup", "punchline"],
        "additionalProperties": False,
    }
    schema = {
        "type": "object",
        "properties": {
            "jokes": {
                "type": "array",
                "items": joke_schema,
                "minItems": JOKES_PER_BATCH,
                "maxItems": JOKES_PER_BATCH,
            }
        },
        "required": ["jokes"],
        "additionalProperties": False,
    }
    prior = "\n".join(f"- {setup}" for setup in prior_setups[-292:]) or "(none)"
    prompt = f"""Write exactly {JOKES_PER_BATCH} completely original, family-friendly jokes for
The Daily Sports Page's Joke of the Day. Use the compact cadence of a classic newspaper joke:
one setup and one punchline. Most setups should be questions, but vary the construction. Cover a
broad mix of everyday life, animals, food, school, work, travel, weather, language, newspapers,
puzzles and sports. Keep each setup under 30 words and each punchline under 20 words. Make every
joke self-contained, clean for all ages, good-natured and easy to understand. Do not use public
figures, brands, stereotypes, insults, death, illness, politics, religion, sex, alcohol or
profanity.
Do not reproduce or closely paraphrase famous jokes, stock one-liners, the Richard Wiseman/LaughLab
collection, or any joke from another source. Avoid the familiar 'long face,' 'chicken crossed the
road,' 'brown and sticky,' 'fun guy,' and 'chess nuts boasting' jokes. Do not repeat an idea,
wordplay mechanism, setup or punchline within the batch or from the prior setups below.

Prior setups to avoid:
{prior}

Return only the requested JSON. This is batch {batch} of {BATCHES}.
"""
    response = client.post(
        "https://api.openai.com/v1/responses",
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "model": os.getenv("AI_MODEL", "gpt-5-mini"),
            "input": prompt,
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "original_daily_jokes",
                    "strict": True,
                    "schema": schema,
                }
            },
        },
    )
    response.raise_for_status()
    return list(json.loads(_response_text(response.json()))["jokes"])


def main() -> None:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise SystemExit("OPENAI_API_KEY is required")

    jokes: list[dict[str, str]] = []
    with httpx.Client(timeout=180.0) as client:
        for batch in range(1, BATCHES + 1):
            generated = _generate_batch(client, api_key, [joke["setup"] for joke in jokes], batch)
            jokes.extend(generated)
            print(f"Generated batch {batch}/{BATCHES}: {len(jokes)} jokes", flush=True)

    if len(jokes) != 365:
        raise ValueError(f"Expected 365 jokes, received {len(jokes)}")
    identities = {_normalized(joke["setup"] + " " + joke["punchline"]) for joke in jokes}
    if len(identities) != len(jokes):
        raise ValueError("Generated joke library contains exact duplicates")
    if any(len(joke["setup"].split()) > 30 for joke in jokes):
        raise ValueError("A joke setup exceeds 30 words")
    if any(len(joke["punchline"].split()) > 20 for joke in jokes):
        raise ValueError("A joke punchline exceeds 20 words")

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(
        json.dumps(
            {
                "title": "The Daily Sports Page Original Joke Library",
                "source": "Original copy generated for TDSP and reviewed before publication",
                "count": len(jokes),
                "jokes": [
                    {
                        "id": index,
                        "setup": joke["setup"].strip(),
                        "punchline": joke["punchline"].strip(),
                    }
                    for index, joke in enumerate(jokes, start=1)
                ],
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {len(jokes)} original jokes to {OUTPUT}")


if __name__ == "__main__":
    main()
