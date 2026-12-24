"""Build a US-public-domain sports excerpt bank from original Gutenberg editions.

Run: python3 scripts/build_sports_quotes.py
The three hand-reviewed quotations already in the bank are retained. Generated
entries are author excerpts, not claims that a player spoke the words aloud.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data/puzzles/sports-quotes.json"
SEED_IDS = {"ruth-baseball-1928", "cobb-sport-1913", "thayer-casey-1888"}
# Original editions published before 1931; Gutenberg identifies these as US public domain.
SOURCES = (
    (75586, "Babe Ruth", "Babe Ruth’s Own Book of Baseball", 1928),
    (33291, "Christy Mathewson", "Pitching in a Pinch", 1912),
    (1451, "William T. Tilden", "The Art of Lawn Tennis", 1921),
    (18048, "William H. Edwards", "Football Days", 1916),
    (58137, "James Dwight", "Lawn-Tennis", None),
    (24595, "Irvin S. Cobb", "Cobb’s Bill-of-Fare", 1913),
    (34950, "R. C. Lehmann and contributors", "Rowing", None),
    (16316, "Outdoor Sports and Games", "Outdoor Sports and Games", None),
    (10028, "Spalding’s Official Baseball Guide", "Spalding’s Official Baseball Guide", 1913),
    (42172, "Every Boy’s Book", "Every Boy’s Book", None),
    (43355, "Punch", "Mr. Punch’s Book of Sport", None),
    (28107, "Harry Vardon", "The Complete Golfer", 1905),
    (52684, "A. G. Steel, R. H. Lyttelton and contributors", "Cricket", None),
    (50373, "Horace G. Hutchinson", "Cricket", None),
    (19975, "John Montgomery Ward", "Base-Ball", None),
    (39743, "Walter Camp", "American Football", None),
    (58702, "E. F. Benson and Eustace Miles", "The Cricket of Abel, Hirst, and Shrewsbury", None),
    (74421, "Montague Shearman and James E. Vincent", "Foot-ball: Its History for Five Centuries", 1885),
    (37136, "Henry Leach", "The Happy Golfer", None),
    (42348, "Henry Leach", "The Spirit of the Links", None),
    (37394, "Horace G. Hutchinson", "Fifty Years of Golf", None),
    (44623, "Bernard Darwin", "The Golf Courses of the British Isles", None),
    (76443, "Florence A. Ballin", "Tennis for Girls", 1919),
    (47254, "Fred Whittaker", "Handbook of Summer Athletic Sports", None),
    (56398, "Ed. James", "Practical Training for Athletic Feats", None),
    (70797, "Anna M. Galbraith", "Personal Hygiene and Physical Training for Women", 1916),
)
SPORT = re.compile(
    r"\b(baseball|base ball|pitcher|pitching|batter|batting|infield|outfield|"
    r"football|quarterback|touchdown|gridiron|tennis|racket|racquet|volley|"
    r"rowing|rower|oars|oar|crew|hockey|skating|golf|cricket|wicket|basketball|basket.ball|"
    r"sport|sports|athlete|athletes|athletic|championship|pennant|shortstop|"
    r"inning|innings|home run|ball field|ball game|playing field|sportsmanship|"
    r"batsman|batsmen|fielder|fielders|golfer|golfers|runner|runners|swimming|"
    r"swimmer|putting|putt|volley|stroke|strokes|base-runner|baseman|pitchers|"
    r"batters|players|player|team|teams|court|match|matches|ball)\b", re.I
)
BAD = re.compile(
    r"[\[\]{}<>_\d“”\"*]|\b(shall|henceforth|negro|savage|race of|nigger|"
    r"copyright|gutenberg|chapter|illustration|fig|plate|ibid|be should|tbe)\b", re.I
)
DEPENDENT = re.compile(r"^(and|but|or|for|he|she|it|they|this|that|these|those|however|then|also)\b", re.I)
ABBREVIATION_END = re.compile(r"\b(Mr|Mrs|Ms|Dr|St|Jr|Sr|Prof|No|Mt|Messrs)\.$", re.I)


def sentences(text: str):
    text = re.sub(r"\[Pg\s+\d+\]", "", text)
    text = re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "", text)
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = " ".join(paragraph.split())
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", paragraph):
            sentence = sentence.strip().replace("’", "'")
            if (
                8 <= len(sentence.split()) <= 18
                and sentence.endswith((".", "?", "!"))
                and sentence[0].isupper()
                and not BAD.search(sentence)
                and not DEPENDENT.search(sentence)
                and not ABBREVIATION_END.search(sentence)
                and not any(char.isalpha() and not char.isascii() for char in sentence)
                and SPORT.search(sentence)
                and not re.search(r"\b[A-Z]\.", sentence)
            ):
                yield sentence


def build() -> list[dict[str, str]]:
    old = json.loads(OUTPUT.read_text(encoding="utf-8"))
    seeds = [entry for entry in old if entry["id"] in SEED_IDS]
    if len(seeds) != len(SEED_IDS):
        raise ValueError("Missing hand-reviewed seed quotations")
    seen = {re.sub(r"\W+", " ", entry["quote"].casefold()).strip() for entry in seeds}
    generated = []
    for ebook, author, title, year in SOURCES:
        url = f"https://www.gutenberg.org/cache/epub/{ebook}/pg{ebook}.txt"
        request = urllib.request.Request(url, headers={"User-Agent": "TDSP public-domain corpus builder/1.0"})
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read().decode("utf-8-sig").replace("\r\n", "\n")
        start = re.search(r"\*\*\* START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK .*?\*\*\*", raw)
        end = re.search(r"\*\*\* END OF (?:THE|THIS) PROJECT GUTENBERG EBOOK .*?\*\*\*", raw)
        if not start or not end or end.start() <= start.end():
            raise ValueError(f"Missing Gutenberg boundaries for {ebook}")
        count = 0
        for sentence in sentences(raw[start.end():end.start()]):
            normalized = re.sub(r"\W+", " ", sentence.casefold()).strip()
            if normalized in seen:
                continue
            seen.add(normalized)
            digest = hashlib.sha256(normalized.encode()).hexdigest()[:20]
            generated.append({
                "id": f"pg{ebook}-{digest}",
                "quote": sentence,
                "attribution": f"{author}, {title}{f' ({year})' if year else ''} — text excerpt",
                "source_url": f"https://www.gutenberg.org/ebooks/{ebook}",
                "rights": "public-domain-us",
                "kind": "author-excerpt",
            })
            count += 1
        print(f"{ebook}: {count} excerpts")
    generated.sort(key=lambda entry: entry["id"])
    return seeds + generated


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minimum", type=int, default=1000)
    args = parser.parse_args()
    entries = build()
    if len(entries) < args.minimum:
        raise SystemExit(f"Only {len(entries)} entries; refusing to replace the bank")
    OUTPUT.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(entries)} entries to {OUTPUT}")
