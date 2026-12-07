"""Build the table behind the "does this look like real words?" check (app/ai/quality.py).

    python -m ml.letter_pairs

What happens:
1. Count the letter pairs of real text: the synthetic training requests (ml/data/train.csv)
   and the TRAIN part of the real survey questions, in English, Russian and Kazakh.
2. Choose the threshold on DEV (gold DEV + survey DEV): the lowest score of a real question
   minus a safety margin, so that no real DEV question is refused.
3. Measure on TEST (gold TEST + survey TEST, never used above) how many real questions would
   be refused, and on made-up nonsense how much of it is caught.
4. Save the table and the numbers to ml/model/letter_pairs.json.

`python -m ml.train` runs this too, so the check always learns from the same data as the model.
"""

import json
import random
from datetime import datetime, timezone

from app import config
from app.ai import quality
from ml.train import GOLD_PATH, SURVEY_PATH, TRAIN_PATH, read_csv

SAFETY_MARGIN = 0.15     # below the lowest real DEV score, so that unusual real texts pass too
EXAMPLES = 5             # refused real questions and missed nonsense shown in the report


def texts_of(rows: list[dict], split: str) -> list[str]:
    return [row["text"] for row in rows if row.get("split") == split]


def made_up_nonsense() -> list[str]:
    """Nonsense to measure the check with: keyboard mashing and random letters (Latin,
    Cyrillic, Kazakh letters), one word repeated, digits, placeholder Latin. The list is
    the same every time (fixed random seed)."""
    rng = random.Random(7)
    latin_rows = ["qwertyuiop", "asdfghjkl", "zxcvbnm"]
    cyrillic_rows = ["йцукенгшщзхъ", "фывапролджэ", "ячсмитьбю"]

    def mashing(rows: list[str]) -> str:
        typed = []
        for _ in range(rng.randint(1, 4)):
            row = rng.choice(rows)
            position, word = rng.randrange(len(row)), ""
            for _ in range(rng.randint(5, 14)):
                position = max(0, min(len(row) - 1, position + rng.choice([-2, -1, 0, 1, 2])))
                word += row[position] if rng.random() > 0.25 else rng.choice("".join(rows))
            typed.append(word)
        return " ".join(typed)

    def random_letters(alphabet: str) -> str:
        return " ".join("".join(rng.choice(alphabet) for _ in range(rng.randint(4, 12)))
                        for _ in range(rng.randint(1, 4)))

    texts = ["ngkjekjjgdlknfgdkf", "asdfasdfasdfasdf", "qwertyuiop asdfghjkl", "фывапролдж ячсмитьбю",
             "аааааааааааааааа", "test test test test", "1234567890 0987654321", "hello hello hello",
             "ывапвыа ывапвыап вап", "кщцуз ощыкп шгнеп ывдлп", "dfgdfg portal dfgdfg",
             "lorem ipsum dolor sit amet"]
    texts += [mashing(latin_rows) for _ in range(150)] + [mashing(cyrillic_rows) for _ in range(150)]
    texts += [random_letters("abcdefghijklmnopqrstuvwxyz") for _ in range(100)]
    texts += [random_letters("абвгдежзийклмнопрстуфхцчшщъыьэюяәғқңөұүһі") for _ in range(100)]
    return texts


def main() -> dict:
    synthetic = read_csv(TRAIN_PATH)
    survey = read_csv(SURVEY_PATH) if SURVEY_PATH.exists() else []
    gold = read_csv(GOLD_PATH)
    learn = [row["text"] for row in synthetic] + texts_of(survey, "train")
    dev = texts_of(gold, "dev") + texts_of(survey, "dev")
    test = texts_of(gold, "test") + texts_of(survey, "test")

    pairs = quality.count_pairs(learn)
    table = quality.prepare({"pairs": pairs})
    lowest = min(value for value in (quality.score(text, table) for text in dev) if value is not None)
    table["threshold"] = round(lowest - SAFETY_MARGIN, 2)

    def refused(texts: list[str]) -> list[str]:
        return [text for text in texts if quality.is_unclear(text, table)]

    nonsense = made_up_nonsense()
    caught = refused(nonsense)
    refused_test = refused(test)
    metrics = {
        "builtAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "learnedFrom": len(learn),
        "letterPairs": len(pairs),
        "dev": {"real": len(dev), "refused": len(refused(dev))},
        "test": {"real": len(test), "refused": len(refused_test), "examples": refused_test[:EXAMPLES]},
        "nonsense": {"made": len(nonsense), "caught": len(caught),
                     "missed": [text for text in nonsense if text not in caught][:EXAMPLES]},
    }
    config.MODEL_DIR.mkdir(parents=True, exist_ok=True)
    config.LETTER_PAIRS_PATH.write_text(json.dumps(
        {"threshold": table["threshold"], "metrics": metrics, "pairs": dict(sorted(pairs.items()))},
        ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"text check: {len(pairs)} letter pairs from {len(learn)} texts, threshold {table['threshold']}"
          f" (lowest real DEV score {lowest:.2f})")
    print(f"  real DEV questions refused:  {metrics['dev']['refused']} of {len(dev)}")
    print(f"  real TEST questions refused: {len(refused_test)} of {len(test)}  {refused_test[:EXAMPLES]}")
    print(f"  made-up nonsense caught:     {len(caught)} of {len(nonsense)}")
    print(f"saved {config.LETTER_PAIRS_PATH.name}")
    return metrics


if __name__ == "__main__":
    main()
