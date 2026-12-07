"""Check the current model on your own examples.

    python -m ml.evaluate my_requests.csv

The CSV file needs the columns: text, category, priority.
This is the most honest test of the model: requests written by people who
did not build it. Collect 50-100 real or realistic requests and run it.
"""

import sys
from pathlib import Path

from app import config
from app.ai import pipeline
from ml.train import read_csv


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    rows = read_csv(Path(sys.argv[1]))
    if not rows:
        sys.exit("The file has no rows.")

    levels = config.PRIORITIES
    category_hits = priority_hits = within_one = auto = auto_hits = 0
    mistakes = []
    for row in rows:
        result = pipeline.triage(row["text"])
        category_ok = result.category == row["category"]
        category_hits += category_ok
        priority_hits += result.priority == row["priority"]
        within_one += abs(levels.index(result.priority) - levels.index(row["priority"])) <= 1
        if not result.needs_review:
            auto += 1
            auto_hits += category_ok
        if not category_ok:
            mistakes.append((row["category"], result.category, result.confidence, row["text"]))

    total = len(rows)
    print(f"requests: {total}")
    print(f"category accuracy:           {category_hits / total:.1%}")
    print(f"routed automatically:        {auto / total:.1%} (accuracy {auto_hits / max(auto, 1):.1%})")
    print(f"sent to manual review:       {1 - auto / total:.1%}")
    print(f"priority, exact:             {priority_hits / total:.1%}")
    print(f"priority, within one level:  {within_one / total:.1%}")
    if mistakes:
        print("\ncategory mistakes (expected -> predicted, confidence):")
        for expected, predicted, confidence, text in mistakes:
            print(f"  {expected} -> {predicted} ({confidence:.0%}): {text[:90]}")


if __name__ == "__main__":
    main()
