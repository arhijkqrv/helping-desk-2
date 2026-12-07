"""Generate the synthetic training set.

    python -m ml.build_dataset

Reads the building blocks from ml/data/phrases.py and writes ml/data/train.csv.
Two kinds of sentences are produced:
  * issues - full sentences ("I can't log in to the student portal");
  * topics - a short service name put into a frame ("I have a question about my stipend").
Each one gets an optional greeting, urgency phrase and closing, plus a little
noise (typos, lower case, Kazakh typed without Kazakh letters). The result is
reproducible: the same SEED always gives the same file.
"""

import csv
import random
from pathlib import Path

from app.ai import priority_rules
from ml.data import phrases as P

SEED = 42
VARIANTS_PER_ISSUE = 8
FRAMES_PER_TOPIC = 4
OUT_PATH = Path(__file__).parent / "data" / "train.csv"

BASE_PRIORITY = {"l": "Low", "m": "Medium", "h": "High", "u": "Urgent"}

# How often each kind of urgency phrase is attached, depending on the base urgency.
MODIFIER_WEIGHTS = {
    "l": {"none": 55, "low": 30, "high": 10, "urgent": 5},
    "m": {"none": 40, "low": 15, "high": 25, "urgent": 20},
    "h": {"none": 50, "high": 25, "urgent": 25},
    "u": {"none": 60, "high": 10, "urgent": 30},
}

# "My exam is tomorrow" only makes sense for these categories.
EXAM_CATEGORIES = {"Academic", "IT", "Finance"}
EXAM_WORDS = ("exam", "экзамен", "емтихан")

QUESTION_STARTS = {
    "en": ("how", "what", "when", "where", "can", "could", "is", "who", "which"),
    "ru": ("как", "где", "когда", "можно", "есть ли", "до какого", "сколько", "какой", "к кому",
           "работает ли"),
    "kk": (),
}
KK_QUESTION_ENDS = (" ма", " ме", " ба", " бе", " па", " пе")
KK_QUESTION_WORDS = ("қалай", "қашан", "қайда", "қай ", "қандай", "кім", "қанша", "неше")

# Many people type Kazakh on a Russian keyboard, without the special letters.
KK_TO_PLAIN = str.maketrans("әғқңөұүһіӘҒҚҢӨҰҮҺІ", "агкноуухиАГКНОУУХИ")


def final_priority(base: str, modifier: str) -> str:
    """Priority label = issue severity combined with what the student says about urgency."""
    if modifier == "urgent":
        return "Urgent"
    if modifier == "high":
        return "Urgent" if base == "u" else "High"
    if modifier == "low":
        return "Low"
    return BASE_PRIORITY[base]


def is_question(lang: str, phrase: str) -> bool:
    lowered = phrase.lower()
    if lowered.startswith(QUESTION_STARTS[lang]):
        return True
    if lang == "kk":
        return lowered.endswith(KK_QUESTION_ENDS) or any(w in lowered for w in KK_QUESTION_WORDS)
    return False


def add_typo(rng: random.Random, text: str) -> str:
    """Swap two neighbouring letters in one longer word."""
    words = text.split(" ")
    candidates = [i for i, word in enumerate(words) if len(word) >= 6 and word.isalpha()]
    if not candidates:
        return text
    i = rng.choice(candidates)
    word = words[i]
    pos = rng.randrange(1, len(word) - 2)
    words[i] = word[:pos] + word[pos + 1] + word[pos] + word[pos + 2:]
    return " ".join(words)


def pick_modifier(rng: random.Random, lang: str, category: str, base: str) -> tuple[str, str]:
    weights = MODIFIER_WEIGHTS[base]
    kind = rng.choices(list(weights), weights=list(weights.values()))[0]
    if kind == "none":
        return kind, ""
    options = P.MODIFIERS[lang][kind]
    if category not in EXAM_CATEGORIES:
        options = [o for o in options if not any(word in o.lower() for word in EXAM_WORDS)]
    return kind, rng.choice(options)


def make_variant(rng: random.Random, lang: str, category: str, phrase: str, base: str) -> tuple[str, str]:
    kind, modifier = pick_modifier(rng, lang, category, base)
    sentence = phrase + ("?" if is_question(lang, phrase) else ".")

    # People in Kazakhstan often mix Kazakh and Russian in one message.
    side_lang = lang
    if lang in ("ru", "kk") and rng.random() < 0.06:
        side_lang = "kk" if lang == "ru" else "ru"

    parts = []
    if rng.random() < 0.5:
        parts.append(rng.choice(P.OPENERS[side_lang]))
    if modifier and rng.random() < 0.3:
        parts += [modifier, sentence]
    else:
        parts += [sentence] + ([modifier] if modifier else [])
    if rng.random() < 0.4:
        parts.append(rng.choice(P.CLOSERS[side_lang]))
    text = " ".join(parts)

    if rng.random() < 0.25:
        text = text.lower()
    if rng.random() < 0.15:
        text = text.rstrip(".!?")
    if rng.random() < 0.10:
        text = add_typo(rng, text)
    if lang == "kk" and rng.random() < 0.15:
        text = text.translate(KK_TO_PLAIN)
    return text, final_priority(base, kind)


def build() -> list[dict]:
    rng = random.Random(SEED)
    rows, seen = [], set()

    def add(text: str, category: str, priority: str, lang: str, group: str) -> None:
        if text in seen:
            return
        seen.add(text)
        # Labels never contradict the safety rules: a question about harassment is
        # at least High even when the sentence frame alone would make it Low.
        priority = priority_rules.combine(priority, priority_rules.detect(text).level)
        rows.append({"text": text, "category": category, "priority": priority,
                     "lang": lang, "group": group})

    for category in P.CATEGORIES:
        for lang in P.LANGUAGES:
            for index, (phrase, base) in enumerate(P.ISSUES[category][lang]):
                group = f"{category}-{lang}-issue{index}"
                add(phrase, category, BASE_PRIORITY[base], lang, group)   # the plain phrase
                for _ in range(VARIANTS_PER_ISSUE):
                    text, priority = make_variant(rng, lang, category, phrase, base)
                    add(text, category, priority, lang, group)

            for index, topic in enumerate(P.TOPICS[category][lang]):
                group = f"{category}-{lang}-topic{index}"
                for frame, base in rng.sample(P.FRAMES[lang], FRAMES_PER_TOPIC):
                    phrase = frame.format(x=topic)
                    phrase = phrase[0].upper() + phrase[1:]
                    text, priority = make_variant(rng, lang, category, phrase, base)
                    add(text, category, priority, lang, group)
    return rows


def main() -> None:
    rows = build()
    with OUT_PATH.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["text", "category", "priority", "lang", "group"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} training examples to {OUT_PATH}")


if __name__ == "__main__":
    main()
