"""Machine translation of FAQ answers between Kazakh, Russian and English (optional).

The model is Tilmash of ISSAI (Nazarbayev University): Meta's NLLB-200 1.3B fine-tuned on the
KazParC corpus of human translations (https://github.com/IS2AI/KazParC). It runs on this
computer, without internet, through CTranslate2 in 8-bit form (about 1.4 GB, made once by
scripts/convert_tilmash.py). Without the model folder or the libraries of
requirements-translate.txt, available() is False and the site works exactly as before.

A translation gets the "Published" mark of the answer it was made from (app/routes_staff.py):
published answer, published translations; hidden answer, hidden translations. The model does not
always use the words of the site ("запрос" instead of "обращение"), so staff should read it.
"""

import importlib.util
import logging
import re
import threading

from app import config

log = logging.getLogger("helpdesk.translate")

# the language codes of NLLB for the languages of the site
CODES = {"en": "eng_Latn", "ru": "rus_Cyrl", "kk": "kaz_Cyrl"}

_lock = threading.Lock()
_engine: dict = {}          # {"translator": ctranslate2.Translator, "tokenizer": tokenizers.Tokenizer}

# A sentence ends with . ! ? or … and the next one starts with a capital letter, a digit,
# a quote or a bracket. The model was trained on single sentences, so it translates them one by one.
SENTENCE_END = re.compile(r"(?<=[.!?…])\s+(?=[\"«(\d\w])(?=[^a-zа-яёәғқңөұүһі])")
# "1. ", "2) ", "- ", "• " at the start of a line stay as they are
LIST_MARK = re.compile(r"^(\s*(?:\d+[.)]|[-•*–])\s+)")

# Names that stay as they are in every language. Left alone, the model translates the name of
# the site ("Help Desk", "Көмек көрсету үстелі"); a made-up word such as ZQXA it copies unchanged
# (12 of 12 test sentences), so a name goes through as ZQXA, ZQXB ... and comes back afterwards.
KEEP = ("Helping Desk",)
KEEP_MARK = "ZQX"


class TranslationError(Exception):
    """The model is there but could not translate the text."""


def available() -> bool:
    """True when the model folder and the libraries are both in place."""
    if not (config.TRANSLATION_MODEL_DIR / "model.bin").is_file():
        return False
    return all(importlib.util.find_spec(name) is not None for name in ("ctranslate2", "tokenizers"))


def split_sentences(line: str) -> list[str]:
    return [part for part in SENTENCE_END.split(line.strip()) if part]


def _load() -> dict:
    with _lock:
        if not _engine:
            import ctranslate2
            from tokenizers import Tokenizer

            folder = config.TRANSLATION_MODEL_DIR
            _engine["translator"] = ctranslate2.Translator(str(folder), device="cpu", compute_type="int8")
            _engine["tokenizer"] = Tokenizer.from_file(str(folder / "tokenizer.json"))
            log.info("Translation model loaded from %s", folder)
    return _engine


def translate(text: str, source: str, target: str) -> str:
    """The text in the target language. Lines and list marks stay where they were."""
    if source not in CODES or target not in CODES:
        # a mistake in the code, never shown to a person (so not a ValueError: those are
        # messages for people and get translated, tests/test_i18n.py)
        raise LookupError(f"Unknown language: {source} -> {target}")
    if source == target or not text.strip():
        return text
    engine = _load()
    tokenizer = engine["tokenizer"]

    kept: dict[str, str] = {}
    for letter, name in zip("ABCDEFGHIJ", KEEP):
        mark = KEEP_MARK + letter
        if re.search(re.escape(name), text, flags=re.IGNORECASE):
            kept[mark] = name
            text = re.sub(re.escape(name), mark, text, flags=re.IGNORECASE)

    # every sentence of every line goes into one batch; the plan puts them back together
    plan: list[tuple[str, int]] = []           # (list mark or line as it is, number of sentences)
    batch: list[list[str]] = []
    for line in text.split("\n"):
        mark = LIST_MARK.match(line)
        prefix = mark.group(1) if mark else ""
        sentences = split_sentences(line[len(prefix):])
        if not sentences:
            plan.append((line, 0))
            continue
        plan.append((prefix, len(sentences)))
        for sentence in sentences:
            tokens = tokenizer.encode(sentence, add_special_tokens=False).tokens
            batch.append([CODES[source], *tokens, "</s>"])

    try:
        results = engine["translator"].translate_batch(
            batch, target_prefix=[[CODES[target]]] * len(batch), beam_size=4, max_decoding_length=256)
    except Exception as error:   # a broken model file, no memory left ...
        log.exception("Translation %s -> %s failed", source, target)
        raise TranslationError(str(error)) from error

    translated = []
    for result in results:
        tokens = result.hypotheses[0][1:]          # the first token is the target language code
        ids = [tokenizer.token_to_id(token) for token in tokens]
        translated.append(tokenizer.decode([i for i in ids if i is not None], skip_special_tokens=True).strip())

    lines, position = [], 0
    for prefix, count in plan:
        if count == 0:
            lines.append(prefix)
            continue
        lines.append(prefix + " ".join(translated[position:position + count]))
        position += count
    result = "\n".join(lines)
    for mark, name in kept.items():
        result = re.sub(re.escape(mark), name, result, flags=re.IGNORECASE)
    return result
