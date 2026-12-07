"""FAQ: answers, suggestions under the request form, feedback and who may edit what."""

from contextlib import closing

import pytest

from app import config, db, faq
from scripts.demo_faq import DEMO_FAQ
from tests.conftest import demo_person

# (text a student types, start of the question that should be suggested; "" = nothing should be suggested)
SUGGESTION_CASES = [
    ("I can't remember the password to my portal account", "I forgot my password"),
    ("не могу войти в портал, забыл пароль", "Я забыл пароль"),
    ("порталға кіре алмай жатырмын, парольді ұмытып қалдым", "Студенттік порталдың"),
    ("стипендия до сих пор не пришла, хотя у всех уже есть", "Мне не пришла"),
    ("Жатақханадан орын алу үшін не істеу керек?", "Жатақханадан орын"),
    ("the wifi in the library is not connecting on my laptop", "Wi-Fi does not"),
    ("Где получить справку о том что я студент", "Как получить справку"),
    ("хочу поговорить с психологом", "Как записаться к психологу"),
    ("в комнате в общаге сломался кран", "В комнате общежития"),
    ("оплатила за семестр а долг висит", "Я оплатил обучение"),
    ("my scholarship did not come this month", "My scholarship"),
    ("Шәкіртақым әлі түспеді", "Маған шәкіртақы"),
    ("how can I retake the exam I failed", "How do I sign up"),
    ("student id card lost, what should I do", "I lost my student ID"),
    ("Потеряла студенческий, как восстановить?", "Я потерял студенческий"),
    ("Психологпен сөйлескім келеді", "Психологқа"),
    ("Wi-Fi жатақханада қосылмай тұр", "Кампуста Wi-Fi"),
    ("забыла зонт в аудитории, где искать потерянные вещи", "Я потерял вещь"),
    ("When will the swimming pool open after renovation?", ""),
    ("Почему в столовой нет вегетарианских блюд?", ""),
    ("Can I take more than 30 credits this semester?", ""),
    ("Қысқы демалыс кезінде асхана жұмыс істей ме?", ""),
    ("qwerty zxcvb lorem ipsum dolor", ""),
    ("Хочу организовать турнир по шахматам среди факультетов", ""),
    ("The projector in classroom 204 does not work", ""),
    ("Меня травят одногруппники", ""),
    ("Кітапхананың жұмыс кестесі қандай?", ""),
    ("Преподаватель не выставил баллы за задание", ""),
    ("How do I join a student club?", ""),
    ("Екі емтиханым бір уақытқа түсіп тұр", ""),
]


@pytest.fixture()
def answers(client):
    """The example answers of scripts/demo_faq.py, published."""
    with closing(db.connect()) as conn:
        for category, versions in DEMO_FAQ:
            for language, (question, answer) in versions.items():
                faq.create(conn, "Admin", category=category, language=language, question=question, answer=answer)
    return client


def suggest(client, text: str) -> list[dict]:
    response = client.post("/api/faq/suggest", json={"text": text})
    assert response.status_code == 200, response.text
    return response.json()


# ------------------------------------------------------------------ suggestions
def test_suggestions_find_the_right_answer_in_three_languages(answers):
    russian = suggest(answers, "не могу войти в портал, забыл пароль")
    assert russian[0]["question"] == "Я забыл пароль от студенческого портала" and russian[0]["language"] == "ru"
    assert suggest(answers, "порталға кіре алмай жатырмын, парольді ұмытып қалдым")[0]["language"] == "kk"
    english = suggest(answers, "my scholarship did not come this month")
    assert english[0]["category"] == "Finance" and 0 < english[0]["score"] <= 1
    assert len(english) <= config.FAQ_SUGGEST_LIMIT


def test_nothing_is_suggested_when_nothing_fits(answers):
    assert suggest(answers, "qwerty zxcvb lorem ipsum dolor") == []
    assert suggest(answers, "Почему в столовой нет вегетарианских блюд?") == []
    assert suggest(answers, "hi") == []                    # too short to say anything
    assert suggest(answers, "") == []


def test_suggestion_quality_on_thirty_questions(answers):
    """The threshold in app/config.py was tuned on these questions; keep at least 90% right.
    Re-run and re-tune when the real answers of the university replace the examples."""
    right = 0
    for text, expected in SUGGESTION_CASES:
        found = suggest(answers, text)
        if expected:
            right += bool(found) and found[0]["question"].startswith(expected)
        else:
            right += found == []
    assert right >= 27, f"only {right} of {len(SUGGESTION_CASES)} handled correctly"


# Second audit, N2: wordings with the words of another department's answer ("студенческий")
# or with few common words. The AI category of the text (app/faq.py, CATEGORY_BOOST) finds them.
AUDIT_CASES = [
    ("не могу войти в портал", "Я забыл пароль"),
    ("не могу войти в студенческий портал", "Я забыл пароль"),
    ("Не могу войти в студенческий портал: ссылка для сброса пароля не работает.", "Я забыл пароль"),
    ("как восстановить доступ к порталу", "Я забыл пароль"),
    ("I can't log in to the student portal", "I forgot my password"),
    ("порталға кіре алмаймын", "Студенттік порталдың"),
    ("wifi не работает в кампусе", "Wi-Fi в кампусе"),
]


def test_the_topic_of_the_text_finds_the_right_answer(answers):
    for text, expected in AUDIT_CASES:
        found = suggest(answers, text)
        assert found and found[0]["question"].startswith(expected), (text, found[:1])


def test_suggestions_work_with_no_answers_at_all(client):
    assert suggest(client, "не могу войти в портал, забыл пароль") == []


def test_search_follows_changes_of_the_answers(answers, login):
    client = answers
    login("IT")
    body = {"category": "IT", "language": "en", "question": "How do I print in the library?",
            "answer": "Send the file to the library printer queue and pay at the desk."}
    created = client.post("/api/faq", json=body).json()
    assert suggest(client, "how can I print my essay in the library")[0]["id"] == created["id"]

    client.put(f"/api/faq/{created['id']}", json={**body, "published": False})        # hidden
    assert suggest(client, "how can I print my essay in the library") == []
    client.put(f"/api/faq/{created['id']}", json={**body, "question": "Where is the swimming pool?",
                                                  "answer": "Next to the sports hall."})
    assert suggest(client, "how can I print my essay in the library") == []
    assert suggest(client, "where is the swimming pool located")[0]["id"] == created["id"]
    client.delete(f"/api/faq/{created['id']}")
    assert suggest(client, "where is the swimming pool located") == []


def test_suggestions_are_rate_limited(answers):
    limit = config.RATE_LIMITS["suggest"][0]
    codes = [answers.post("/api/faq/suggest", json={"text": "забыл пароль от портала"}).status_code
             for _ in range(limit + 1)]
    assert codes[:limit] == [200] * limit and codes[-1] == 429


# --------------------------------------------------------------------- FAQ page
def test_public_list_shows_only_published_answers(answers, login):
    public = answers.get("/api/faq").json()
    assert len(public["articles"]) == len(DEMO_FAQ) * 3
    assert set(public["languages"]) == {"en", "ru", "kk"} and public["categoryLabels"]["Other"] == "Student Support"
    assert "views" not in public["articles"][0]             # statistics are for staff only
    assert public["minChars"] == answers.get("/api/config").json()["limits"]["suggestMinChars"]

    login("IT")
    mine = answers.get("/api/faq/manage").json()["articles"]
    answers.put(f"/api/faq/{mine[0]['id']}", json={
        "category": "IT", "language": mine[0]["language"], "question": mine[0]["question"],
        "answer": mine[0]["answer"], "published": False})
    assert len(answers.get("/api/faq").json()["articles"]) == len(DEMO_FAQ) * 3 - 1
    assert answers.post(f"/api/faq/{mine[0]['id']}/view").status_code == 404        # hidden answers can not be opened


def test_views_and_feedback_are_counted(answers, login):
    article = suggest(answers, "my scholarship did not come this month")[0]
    answers.post(f"/api/faq/{article['id']}/view")
    answers.post(f"/api/faq/{article['id']}/view")
    assert answers.post(f"/api/faq/{article['id']}/feedback", json={"helpful": True, "source": "form"}).status_code == 200
    answers.post(f"/api/faq/{article['id']}/feedback", json={"helpful": True, "source": "faq"})
    answers.post(f"/api/faq/{article['id']}/feedback", json={"helpful": False})
    assert answers.post(f"/api/faq/{article['id']}/feedback", json={"helpful": True, "source": "x"}).status_code == 400
    assert answers.post("/api/faq/99999/feedback", json={"helpful": True}).status_code == 404

    login("Finance")
    row = next(a for a in answers.get("/api/faq/manage").json()["articles"] if a["id"] == article["id"])
    assert (row["views"], row["helpfulYes"], row["helpfulNo"]) == (2, 2, 1)

    # only "helped" under the request form counts as a request that was not needed
    numbers = answers.get("/api/analytics?days=7").json()["faq"]
    assert numbers["solvedWithoutRequest"] == 1 and numbers["shareOfAllQuestions"] == 1.0
    assert numbers["demoSolved"] == 0 and not numbers["top"][0]["isDemo"]
    assert numbers["published"] == 6 and numbers["top"][0]["question"] == article["question"]
    login("IT")
    assert answers.get("/api/analytics?days=7").json()["faq"]["solvedWithoutRequest"] == 0     # not their answer


# ------------------------------------------------------------------- permissions
def test_departments_edit_only_their_own_answers(client, login):
    body = {"category": "IT", "language": "ru", "question": "Как подключить VPN?", "answer": "Установите клиент."}
    assert client.post("/api/faq", json=body).status_code == 401
    assert client.get("/api/faq/manage").status_code == 401

    login("Finance")
    assert client.get("/api/faq/manage").json()["categories"] == ["Finance"]
    refused = client.post("/api/faq", json=body)
    assert refused.status_code == 403 and "own department" in refused.json()["error"]

    login("IT")
    created = client.post("/api/faq", json=body).json()
    assert created["createdBy"] == demo_person("IT")["name"] and created["published"]
    assert client.put(f"/api/faq/{created['id']}", json={**body, "category": "Finance"}).status_code == 403

    login("Finance")
    assert client.put(f"/api/faq/{created['id']}", json=body).status_code == 404
    assert client.delete(f"/api/faq/{created['id']}").status_code == 404

    login("Admin")
    assert len(client.get("/api/faq/manage").json()["categories"]) == len(config.CATEGORIES)
    moved = client.put(f"/api/faq/{created['id']}", json={**body, "category": "Finance"}).json()
    assert moved["category"] == "Finance"
    assert client.delete(f"/api/faq/{created['id']}").json() == {"success": True}


def test_answers_are_validated(client, login):
    login("IT")
    good = {"category": "IT", "language": "en", "question": "Q?", "answer": "A."}
    for change, word in [({"category": "Cooking"}, "category"), ({"language": "de"}, "English"),
                         ({"question": "  "}, "question"), ({"answer": ""}, "answer"),
                         ({"question": "x" * 300}, "too long")]:
        response = client.post("/api/faq", json={**good, **change})
        assert response.status_code == 400 and word in response.json()["error"]
