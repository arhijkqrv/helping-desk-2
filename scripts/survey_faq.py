"""Answers that students wrote in the survey, as hidden FAQ drafts.

    python -m scripts.survey_faq

The survey (see ml/survey.py) also asked students how they solved their problems.
The answers listed below were picked by hand because they state a fact (where, when,
how) rather than an opinion, a wish or "I don't know". They are the words of students
from the end of 2024, so the team must check every one, rewrite it in the voice of the
university and only then publish it in the FAQ editor of the desk.

The drafts are stored hidden from students and marked "Student survey (draft)".
Running the script again adds nothing twice.
"""

import csv
from contextlib import closing

from app import config, db, faq
from ml.survey import OUT_PATH as SURVEY_PATH

AUTHOR = "Student survey (draft)"

# ids of ml/data/survey_questions.csv whose answers can become FAQ entries
SURVEY_ANSWERS = [
    "S001-02", "S001-03", "S001-04", "S006-01", "S006-02", "S006-03", "S006-04", "S008-01", "S008-02", "S008-03",
    "S008-04", "S010-01", "S011-01", "S011-04", "S015-01", "S015-02", "S015-03", "S017-01", "S017-02", "S033-03",
    "S037-03", "S040-07", "S042-01", "S042-02", "S042-03", "S042-05", "S044-01", "S044-02", "S044-04", "S048-01",
    "S048-04", "S054-04", "S066-06", "S070-01", "S070-08", "S072-03", "S073-07", "S074-04", "S078-01", "S083-01",
    "S086-01", "S086-02", "S086-03", "S086-07", "S086-08", "S096-01", "S096-02", "S096-03", "S096-04", "S101-02",
    "S103-01", "S103-04", "S106-05", "S111-03", "S111-04", "S111-06", "S111-08", "S111-09", "S111-10", "S111-12",
    "S111-13", "S114-04", "S135-06", "S135-08", "S152-01", "S152-02", "S152-04", "S152-05", "S154-01", "S154-02",
    "S154-05", "S161-01",
]


def add_drafts(conn) -> int:
    with SURVEY_PATH.open(encoding="utf-8", newline="") as handle:
        rows = {row["id"]: row for row in csv.DictReader(handle)}
    existing = {row["question"] for row in conn.execute("SELECT question FROM faq_articles")}
    added = 0
    for item in SURVEY_ANSWERS:
        row = rows.get(item)
        if row is None or not row["answer"] or row["category"] not in config.CATEGORIES:
            continue
        question = row["text"][:config.FAQ_QUESTION_MAX]
        if question in existing:
            continue
        faq.create(conn, AUTHOR, category=row["category"], language=row["lang"], question=question,
                   answer=row["answer"][:config.FAQ_ANSWER_MAX], published=False)
        existing.add(question)
        added += 1
    return added


def main() -> None:
    db.init_db()
    with closing(db.connect()) as conn:
        added = add_drafts(conn)
    print(f"Added {added} hidden FAQ drafts from the survey. Check them in the FAQ editor of the desk, "
          "rewrite them and publish the ones that are right.")


if __name__ == "__main__":
    main()
