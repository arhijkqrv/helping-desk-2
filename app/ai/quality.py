"""Is the description of a request made of real words?

Students sometimes send keyboard mashing such as "ngkjekjjgdlknfgdkf". The AI would still
guess a category for it - with a high confidence when one real word is inside - so the
description is checked before the request is sent (user story 2, scenario 3: no unreliable
classification).

How the check works. ml/letter_pairs.py counted how often one letter follows another in
the real words of the training data (English, Russian and Kazakh); the start and the end
of a word count as letters too. Real words are made of common pairs ("st", "на", "th").
Random typing is full of pairs that real words almost never have ("jj", "kf", "щз"). The
score of a text is the average log-probability of its letter pairs: about -2.5 for real
words, below -4 for keyboard mashing. Below the threshold chosen on DEV the text "does not
look like real words". A text that repeats one word ("test test test") is unclear too.

The check never decides alone: the student can still send the text ("Send anyway"). Such a
request takes the separate "unclear" path (app/services.py).
"""

import json
import math
import re
import threading
import unicodedata

from app import config

WORD = re.compile(r"[^\W\d_]+")      # runs of letters: digits, signs and spaces are not judged
ABBREVIATION_MAX = 5                 # FX, GPA, ICPC, ЕНТ: short words in capitals are not judged
SMOOTHING = 0.1                      # a pair never seen in the training data still gets a small chance

_lock = threading.Lock()
_table: dict | None = None


# ----------------------------------------------------------------- the score
def words(text: str) -> list[str]:
    """The words that are judged, in lower case.

    Inside ordinary text, short words in capitals are abbreviations (GPA, ЕНТ) and are
    skipped. A text written entirely in capitals is judged as it is.
    """
    text = unicodedata.normalize("NFKC", text or "")
    shouting = text.isupper()
    return [word.lower().replace("ё", "е") for word in WORD.findall(text)
            if shouting or not (word.isupper() and len(word) <= ABBREVIATION_MAX)]


def count_pairs(texts: list[str]) -> dict[str, int]:
    """How often each letter follows another. "^" marks the start of a word, "$" its end."""
    pairs: dict[str, int] = {}
    for text in texts:
        for word in words(text):
            marked = f"^{word}$"
            for first, second in zip(marked, marked[1:]):
                pairs[first + second] = pairs.get(first + second, 0) + 1
    return pairs


def prepare(saved: dict) -> dict:
    """Add what the score needs: how often each letter starts a pair, and how many letters there are."""
    starts: dict[str, int] = {}
    alphabet = set()
    for pair, count in saved["pairs"].items():
        starts[pair[0]] = starts.get(pair[0], 0) + count
        alphabet.update(pair)
    return {**saved, "starts": starts, "alphabetSize": len(alphabet)}


def score(text: str, table: dict) -> float | None:
    """Average log-probability of the letter pairs (higher = more like real words).
    None when the text has no letters at all."""
    pairs, starts, size = table["pairs"], table["starts"], table["alphabetSize"]
    total, count = 0.0, 0
    for word in words(text):
        marked = f"^{word}$"
        for first, second in zip(marked, marked[1:]):
            chance = (pairs.get(first + second, 0) + SMOOTHING) / (starts.get(first, 0) + SMOOTHING * size)
            total += math.log(chance)
            count += 1
    return total / count if count else None


def repeats_itself(text: str) -> bool:
    """Three or more words, and most of them the same: "test test test", "hello hello hello"."""
    found = words(text)
    return len(found) >= 3 and len(set(found)) / len(found) < 0.5


def is_unclear(text: str, table: dict) -> bool:
    value = score(text, table)
    return value is None or value < table["threshold"] or repeats_itself(text)


# --------------------------------------------------------------- in the site
def load() -> dict:
    """The table of letter pairs (ml/model/letter_pairs.json); it is built first when missing."""
    global _table
    with _lock:
        if _table is None:
            if not config.LETTER_PAIRS_PATH.exists():
                print("[text check] No letter pair table - building it now...")
                from ml import letter_pairs
                letter_pairs.main()
            _table = prepare(json.loads(config.LETTER_PAIRS_PATH.read_text(encoding="utf-8")))
        return _table


def looks_unclear(text: str) -> bool:
    """True when the text does not look like real words (see the description at the top)."""
    return is_unclear(text, load())


def report() -> dict:
    """How the check was measured, for the AI model page."""
    table = load()
    return {"threshold": table["threshold"], **table["metrics"]}
