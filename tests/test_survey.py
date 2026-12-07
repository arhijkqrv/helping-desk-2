"""Real questions of students from the survey: splitting, privacy, splits, training data, FAQ drafts."""

import csv
import re
from collections import Counter
from contextlib import closing

from app import config, db
from ml import survey, train
from scripts import survey_faq


# ------------------------------------------------------------- one answer
def test_numbered_lists_are_split_into_questions():
    assert survey.items("1) How to equalize grades?\n2) Where is the wardrobe?") == [
        ("1", "How to equalize grades?"), ("2", "Where is the wardrobe?")]
    # numbers written on one line, and a question that goes on in the next line
    assert survey.items("1. Where is the library? 2. When does it open?") == [
        ("1", "Where is the library?"), ("2", "When does it open?")]
    assert survey.items("1. Why is there no microwave\non our floor?\n2. Where is the laundry?") == [
        ("1", "Why is there no microwave on our floor?"), ("2", "Where is the laundry?")]
    # without numbers every line is a question; several questions in one line are split
    assert [text for _, text in survey.items("Где банкомат?\nКак стирать вещи?")] == ["Где банкомат?", "Как стирать вещи?"]
    assert [text for _, text in survey.items("Where is the gym? How much does it cost?")] == [
        "Where is the gym?", "How much does it cost?"]
    assert survey.items("ok\n\n123") == []                  # too short or no letters: not a question


def test_private_details_are_removed():
    text = "Write to my.name@gmail.com or call +7 701 123 45 67. Why Askar advisor's group has no python?"
    cleaned = survey.private_details_removed(text)
    assert "gmail" not in cleaned and "701" not in cleaned and "Askar" not in cleaned
    assert "[email]" in cleaned and "[phone]" in cleaned and "[name] advisor's" in cleaned


def test_language_of_mixed_questions():
    assert survey.language_of("How to connect to SDU_WiFi?") == "en"
    assert survey.language_of("how to get selected for a technо park?") == "en"     # one Cyrillic letter
    assert survey.language_of("Как получить attendance на Physical Education?") == "ru"
    assert survey.language_of("Withdrawal деген не?") == "kk"
    assert survey.language_of("Клубтарды кайдан корсем болады?") == "kk"           # Kazakh typed without ә, қ...
    assert survey.language_of("Жатақхана тек ұлдарға арналған ба?") == "kk"


def test_survey_groups_and_splits():
    assert survey.survey_group("University related/По университету/Университет бойынша") == "university"
    assert survey.survey_group("Dormitory related/По общежитию/Жатақхана бойынша") == "dormitory"
    assert survey.survey_group("Both of them") == "both"
    shares = Counter(survey.split_of(number) for number in range(2000))
    assert abs(shares["test"] / 2000 - 0.35) < 0.04 and abs(shares["dev"] / 2000 - 0.15) < 0.04
    assert survey.split_of(17) == survey.split_of(17)                               # always the same


def test_categories_filled_in_by_hand_are_kept(tmp_path, monkeypatch):
    sheet = [["Timestamp", "Category", "Questions", "Solutions"],
             ["1", "University related", "1) Where is the library?\n2) How to get a certificate?", "1) Block F\n2) Portal"],
             ["2", "Dormitory related", "Почему нет горячей воды в общежитии?", ""]]
    monkeypatch.setattr(survey, "read", lambda path: {"Sheet": sheet})
    monkeypatch.setattr(survey, "OUT_PATH", tmp_path / "questions.csv")
    survey.main("survey.xlsx")
    rows = list(csv.DictReader(survey.OUT_PATH.open(encoding="utf-8")))
    assert [(row["id"], row["answer"], row["survey_group"]) for row in rows] == [
        ("S001-01", "Block F", "university"), ("S001-02", "Portal", "university"), ("S002-01", "", "dormitory")]
    rows[1]["category"] = "Academic"                                                # a person labels one question
    with survey.OUT_PATH.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=survey.FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    survey.main("survey.xlsx")                                                      # a newer export comes in
    again = {row["id"]: row["category"] for row in csv.DictReader(survey.OUT_PATH.open(encoding="utf-8"))}
    assert again == {"S001-01": "", "S001-02": "Academic", "S002-01": ""}


# ----------------------------------------------------------- the data file
def test_the_survey_file_of_the_project_is_clean():
    rows = list(csv.DictReader(survey.OUT_PATH.open(encoding="utf-8")))
    assert len(rows) > 1000 and len({row["id"] for row in rows}) == len(rows)
    assert {row["category"] for row in rows} <= set(config.CATEGORIES) | {"not a request"}
    assert {row["lang"] for row in rows} == {"en", "ru", "kk"}
    text = survey.OUT_PATH.read_text(encoding="utf-8")
    assert not re.search(r"[\w.+-]+@[\w-]+\.\w+", text)                            # no email addresses
    splits = {}
    for row in rows:                                                               # one person, one part
        assert splits.setdefault(row["response"], row["split"]) == row["split"]


def test_training_uses_only_questions_with_a_category():
    parts = train.read_survey()
    assert parts["train"] and parts["dev"] and parts["test"]
    for rows in parts.values():
        assert all(row["category"] in config.CATEGORIES for row in rows)
    trained_on = {row["response"] for row in parts["train"]}
    assert not trained_on & {row["response"] for row in parts["test"]}             # no respondent in both


# ------------------------------------------------------------- FAQ drafts
def test_survey_answers_become_hidden_faq_drafts(client):
    with closing(db.connect()) as conn:
        added = survey_faq.add_drafts(conn)
        assert survey_faq.add_drafts(conn) == 0                                    # nothing twice
        rows = conn.execute("SELECT * FROM faq_articles").fetchall()
    assert added == len(rows) == len(survey_faq.SURVEY_ANSWERS)
    assert all(not row["published"] and row["created_by"] == survey_faq.AUTHOR for row in rows)
    assert client.get("/api/faq").json()["articles"] == []                         # students see nothing yet
    library = client.post("/api/faq/suggest", json={"text": "What are the library opening hours?"})
    assert library.json() == []
