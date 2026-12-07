"""Turn the decisions of staff into training data.

    python -m ml.export_feedback
    python -m ml.train

Writes ml/data/feedback.csv with every resolved request (demo requests are
skipped): the text plus the FINAL category and priority, i.e. after any
correction by staff. `ml.train` adds this file to the training data, so the
model learns from its own mistakes. Texts that do not look like real words
(app/ai/quality.py) are left out: the model must not learn from keyboard mashing.

The file contains real student messages - keep it private.
"""

import csv
from contextlib import closing

from app import db, services
from app.ai import quality
from ml.train import FEEDBACK_PATH


def main() -> None:
    with closing(db.connect()) as conn:
        rows = conn.execute(
            """SELECT id, subject, problem, clarification, category, priority, language FROM requests
               WHERE status = 'Resolved' AND is_demo = 0 AND anonymised_at IS NULL AND unclear = 0
               ORDER BY id""").fetchall()
    rows = [row for row in rows if not quality.looks_unclear(services.text_for_ai(row))]
    with FEEDBACK_PATH.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["text", "category", "priority", "lang", "group"])
        for row in rows:
            writer.writerow([services.text_for_ai(row), row["category"], row["priority"], row["language"],
                             f"feedback-{row['id']}"])
    print(f"Wrote {len(rows)} examples to {FEEDBACK_PATH}")


if __name__ == "__main__":
    main()
