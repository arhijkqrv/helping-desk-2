"""FAQ: answers to frequent questions.

The same answers are used in three places:
  1. the public FAQ page;
  2. suggestions under the request form while a student is typing
     (if an answer helps, no request has to be sent);
  3. ready answers for staff inside a conversation.

Similar answers are found with TF-IDF vectors and cosine similarity: the text
of the student and every FAQ entry are turned into vectors of word and
character n-gram weights, and the entries whose vectors point in the most
similar direction win. The search runs only among the answers written in the
language of the student's text, so common words of that language ("the",
"что", "және") get a low weight and do not create false matches.
It compares wording, not meaning: a synonym that is written completely
differently will not be found.
"""

import sqlite3
import threading

from sklearn.feature_extraction.text import HashingVectorizer, TfidfTransformer
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.pipeline import FeatureUnion, Pipeline

from app import config, db, routing
from app.ai import classifier
from app.ai.text import normalize

_lock = threading.Lock()
# {"signature": ..., "languages": {"ru": {"ids": [...], "question": (features, matrix), "whole": (features, matrix)}}}
_index: dict = {"signature": None, "languages": {}}

# The question says best what an answer is about, so it gets most of the weight;
# the full text (question + answer) adds the words that only appear in the answer.
QUESTION_WEIGHT = 0.7

# The AI model that routes requests (app/ai/classifier.py) also says what the text is about.
# Answers of that category get up to CATEGORY_BOOST more weight, so a text that shares only a
# common word with the answer of another department does not win: "не могу войти в студенческий
# портал" is about IT, not about "Я потерял студенческий билет" (second audit, N2).
CATEGORY_BOOST = 1.0


# ----------------------------------------------------------------------- views
def article_view(row: sqlite3.Row, *, for_staff: bool = False) -> dict:
    view = {
        "id": row["id"],
        "category": row["category"],
        "language": row["language"],
        "question": row["question"],
        "answer": row["answer"],
        "isDemo": bool(row["is_demo"]),
    }
    if for_staff:
        view.update(published=bool(row["published"]), views=row["views"],
                    helpfulYes=row["helpful_yes"], helpfulNo=row["helpful_no"],
                    createdBy=row["created_by"], updatedAt=row["updated_at"],
                    translatedFrom=row["translated_from"])
    return view


def list_published(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM faq_articles WHERE published = 1 ORDER BY category, language, id").fetchall()


def can_manage(staff: dict, category: str) -> bool:
    """A department looks after the answers of its own category; the admin after all."""
    return staff["isAdmin"] or routing.route(category, False) == staff["department"]


# ---------------------------------------------------------------------- search
def invalidate() -> None:
    """Call after any change of the articles: the search index is rebuilt on the next search."""
    with _lock:
        _index["signature"] = None


def _counts(**options) -> Pipeline:
    """n-gram counts turned into TF-IDF weights.

    HashingVectorizer keeps every n-gram, also those that no answer contains. Such unseen
    n-grams get the highest "rare" weight, so a text about something else is not taken
    for a match only because a few common words coincide.
    """
    return Pipeline([
        ("count", HashingVectorizer(n_features=2 ** 18, alternate_sign=False, norm=None, **options)),
        ("tfidf", TfidfTransformer(sublinear_tf=True)),
    ])


def _vectors(texts: list[str]) -> tuple:
    """Vectors of a list of texts: character n-grams (word forms, typos) and words."""
    features = FeatureUnion([
        ("char", _counts(analyzer="char_wb", ngram_range=(2, 5))),
        ("word", _counts(analyzer="word", ngram_range=(1, 2), token_pattern=r"(?u)\b\w+\b",
                         stop_words=sorted(classifier.STOPWORDS))),
    ])
    return features, features.fit_transform(texts)


def _get_index(conn: sqlite3.Connection) -> dict:
    """Vectors of the published answers, one set per language. Rebuilt only when the answers change."""
    signature = tuple(conn.execute(
        "SELECT COUNT(*), COALESCE(MAX(updated_at), ''), COALESCE(SUM(id), 0) "
        "FROM faq_articles WHERE published = 1").fetchone())
    with _lock:
        if _index["signature"] == signature:
            return _index
        languages = {}
        for language in config.LANGUAGES:
            rows = [row for row in list_published(conn) if row["language"] == language]
            if rows:
                languages[language] = {
                    "ids": [row["id"] for row in rows],
                    "categories": [row["category"] for row in rows],
                    "question": _vectors([normalize(row["question"]) for row in rows]),
                    "whole": _vectors([normalize(f"{row['question']} {row['answer']}") for row in rows]),
                }
        _index.update(signature=signature, languages=languages)
        return _index


def _similarity(index: dict, part: str, clean: str):
    features, matrix = index[part]
    return cosine_similarity(features.transform([clean]), matrix)[0]


def search(conn: sqlite3.Connection, text: str, *, limit: int = config.FAQ_SUGGEST_LIMIT,
           min_score: float | None = None) -> list[dict]:
    """The published answers most similar to the text, best first. Empty when nothing is close."""
    clean = normalize(text)
    if len(clean) < config.FAQ_SUGGEST_MIN_CHARS:
        return []
    index = _get_index(conn)["languages"].get(classifier.detect_language(text))
    if index is None:
        return []      # no answers in the language of the text yet
    min_score = config.FAQ_SUGGEST_MIN_SCORE if min_score is None else min_score
    scores = (QUESTION_WEIGHT * _similarity(index, "question", clean)
              + (1 - QUESTION_WEIGHT) * _similarity(index, "whole", clean))
    if CATEGORY_BOOST:
        probabilities = classifier.predict(text).probabilities
        scores = scores * [1 + CATEGORY_BOOST * probabilities.get(category, 0.0) for category in index["categories"]]
    best = sorted(zip(scores, index["ids"]), reverse=True)[:limit]
    found = []
    for score, article_id in best:
        if score < min_score:
            break
        row = conn.execute("SELECT * FROM faq_articles WHERE id = ? AND published = 1", (article_id,)).fetchone()
        if row is not None:
            found.append({**article_view(row), "score": round(float(score), 3)})
    return found


# --------------------------------------------------------------------- changes
def create(conn: sqlite3.Connection, staff_name: str, *, category: str, language: str, question: str,
           answer: str, published: bool = True, is_demo: bool = False,
           translated_from: int | None = None) -> sqlite3.Row:
    now = db.to_iso(db.utcnow())
    cursor = conn.execute(
        """INSERT INTO faq_articles (category, language, question, answer, published, is_demo,
                                     created_by, created_at, updated_at, translated_from)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (category, language, question, answer, int(published), int(is_demo), staff_name, now, now,
         translated_from))
    conn.commit()
    invalidate()
    return conn.execute("SELECT * FROM faq_articles WHERE id = ?", (cursor.lastrowid,)).fetchone()


def languages_with(conn: sqlite3.Connection, row: sqlite3.Row) -> set[str]:
    """The languages an answer already exists in: its own and those of its machine translations."""
    translations = conn.execute("SELECT language FROM faq_articles WHERE translated_from = ?", (row["id"],))
    return {row["language"], *(other["language"] for other in translations)}


def update(conn: sqlite3.Connection, article_id: int, *, category: str, language: str, question: str,
           answer: str, published: bool) -> sqlite3.Row:
    conn.execute(
        """UPDATE faq_articles SET category = ?, language = ?, question = ?, answer = ?, published = ?,
               updated_at = ? WHERE id = ?""",
        (category, language, question, answer, int(published), db.to_iso(db.utcnow()), article_id))
    conn.commit()
    invalidate()
    return conn.execute("SELECT * FROM faq_articles WHERE id = ?", (article_id,)).fetchone()


def delete(conn: sqlite3.Connection, article_id: int) -> None:
    conn.execute("DELETE FROM faq_articles WHERE id = ?", (article_id,))
    conn.commit()
    invalidate()


# -------------------------------------------------------------------- feedback
def record_view(conn: sqlite3.Connection, article_id: int) -> None:
    conn.execute("UPDATE faq_articles SET views = views + 1 WHERE id = ? AND published = 1", (article_id,))
    conn.commit()


def record_feedback(conn: sqlite3.Connection, row: sqlite3.Row, helpful: bool, from_form: bool) -> None:
    """Count "this helped" / "this did not help". A "helped" pressed under the request form
    also counts as a request that did not have to be sent."""
    column = "helpful_yes" if helpful else "helpful_no"
    conn.execute(f"UPDATE faq_articles SET {column} = {column} + 1 WHERE id = ?", (row["id"],))
    if helpful and from_form:
        conn.execute(
            "INSERT INTO faq_deflections (article_id, category, language, is_demo, created_at) VALUES (?, ?, ?, ?, ?)",
            (row["id"], row["category"], row["language"], row["is_demo"], db.to_iso(db.utcnow())))
    conn.commit()
