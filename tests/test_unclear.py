"""Descriptions that do not look like real words (app/ai/quality.py): the check before
sending, "Send anyway" and the separate path of such a request.
User story 2, scenario 3: no unreliable classification of ambiguous text."""

from contextlib import closing
from datetime import timedelta

from app import config, db, services
from app.ai import quality
from ml import export_feedback
from tests.conftest import become_student, queue

MASHING = "ngkjekjjgdlknfgdkf"
PORTAL = "I can't log in to the student portal, the password reset link does not work"

REAL = [
    PORTAL,
    "Не пришла стипендия в этом месяце, хотя у всех уже есть",
    "Жатақханада ыстық су жоқ, үш күн болды",
    "Платонуста бағам көрінбейді",
    "Что такое FX?",                        # an abbreviation in capitals
    "My GPA is wrong in the transcript",
    "НЕ МОГУ ВОЙТИ В ПОРТАЛ",              # everything in capitals
    "CSS 105 exam retake",                  # a course code
]
NONSENSE = [MASHING, "asdfasdfasdfasdf", "фывапролдж ячсмитьбю", "аааааааааааааааа",
            "test test test test", "1234567890 0987654321", "dfgdfg portal dfgdfg"]


def send(client, problem: str, **extra):
    become_student(client)
    return client.post("/api/requests", json={"subject": "Help", "problem": problem, **extra})


# ------------------------------------------------------------------ the check
def test_real_requests_pass_the_check():
    assert [text for text in REAL if quality.looks_unclear(text)] == []


def test_nonsense_is_caught():
    assert [text for text in NONSENSE if not quality.looks_unclear(text)] == []


def test_the_check_was_measured_honestly():
    """The threshold was chosen on DEV; the TEST questions and the made-up nonsense were not
    used for it (ml/letter_pairs.py)."""
    report = quality.report()
    assert report["dev"]["refused"] == 0
    assert report["test"]["refused"] <= 0.01 * report["test"]["real"]
    assert report["nonsense"]["caught"] >= 0.95 * report["nonsense"]["made"]


# ---------------------------------------------------------- before sending
def test_nonsense_is_stopped_before_sending(client):
    response = send(client, MASHING)
    assert response.status_code == 400
    assert response.json() == {"error": config.UNCLEAR_TEXT_ERROR, "field": "problem", "code": "unclear_text"}
    with closing(db.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0] == 0


def test_try_a_request_shows_the_check(client, login):
    login("Admin")
    mashing = client.post("/api/model/classify", json={"text": MASHING}).json()
    assert mashing["unclear"] is True and mashing["languageLabel"] == "Language not recognised"
    portal = client.post("/api/model/classify", json={"text": PORTAL}).json()
    assert portal["unclear"] is False and portal["languageLabel"] == "English"


# ------------------------------------------------------------- the separate path
def test_send_anyway_asks_the_student_and_no_department(client, login):
    sent = send(client, MASHING, sendUnclear=True).json()
    assert sent["unclear"] and sent["status"] == config.WAITING and sent["workflow"] == "unclear"
    assert sent["department"] == "Other"                          # parked at the manual-check desk
    assert "could not understand" in sent["messages"][0]["body"]   # the automatic question
    with closing(db.connect()) as conn:
        recipients = {row["recipient"] for row in conn.execute("SELECT recipient FROM notifications")}
    assert recipients == {"student@university.edu"}                # no department got an email
    assert client.get("/api/student/requests").json()[0]["unclear"] is True

    login("Other")
    card = queue(client)[0]
    assert card["unclear"] and card["languageLabel"] == "Language not recognised"


def test_unclear_requests_stay_out_of_the_statistics(client, submit, login):
    submit(PORTAL)
    send(client, MASHING, sendUnclear=True)
    login("Admin")
    totals = client.get("/api/analytics").json()["totals"]
    assert (totals["total"], totals["unclear"], totals["unclearOpen"]) == (1, 1, 1)


def test_a_clear_answer_routes_the_request(client, login):
    sent = send(client, MASHING, sendUnclear=True).json()
    code = sent["trackingCode"]
    answered = client.post(f"/api/track/{code}/messages", json={"body": PORTAL}).json()
    assert not answered["unclear"] and answered["status"] == "New"
    assert (answered["department"], answered["category"]) == ("IT", "IT")
    assert "Sent to IT" in [event["message"] for event in answered["events"]]
    with closing(db.connect()) as conn:
        row = conn.execute("SELECT * FROM requests").fetchone()
        subjects = [r["subject"] for r in conn.execute(
            "SELECT subject FROM notifications WHERE recipient = 'it@example.com'")]
    assert (row["problem"], row["clarification"]) == (MASHING, PORTAL)    # the original text is kept
    # the automatic question keeps its own name after the request moved to IT
    assert answered["messages"][0]["name"] == services.AUTOMATIC
    assert len(subjects) == 1 and "New IT request" in subjects[0]          # IT hears about it only now
    login("IT")
    assert [card["trackingCode"] for card in queue(client)] == [code]


def test_waiting_for_the_explanation_does_not_use_up_the_deadline(client):
    start = db.utcnow() - timedelta(hours=30)
    with closing(db.connect()) as conn:
        row = services.create_request(conn, "A", "a@university.edu", MASHING, subject="Help",
                                      now=start, unclear=True)
        row, notices = services.student_reply(conn, row, PORTAL, now=start + timedelta(hours=30))
    assert notices == ["explained"]
    hours = config.SLA_HOURS[row["priority"]]
    assert db.from_iso(row["due_at"]) == start + timedelta(hours=30 + hours)


def test_an_unclear_answer_goes_to_a_person(client, login):
    sent = send(client, MASHING, sendUnclear=True).json()
    answered = client.post(f"/api/track/{sent['trackingCode']}/messages",
                           json={"body": "фывапролдж ячсмитьбю"}).json()
    assert answered["unclear"] and answered["status"] == "New" and answered["department"] == "Other"
    login("Other")
    card = queue(client)[0]
    assert card["unclear"] and card["status"] == "New"


def test_a_person_who_moves_it_has_understood_it(client, login):
    send(client, MASHING, sendUnclear=True)
    login("Other")
    request_id = queue(client)[0]["id"]
    moved = client.patch(f"/api/department/requests/{request_id}", json={"department": "IT"}).json()["request"]
    assert not moved["unclear"] and moved["workflow"] == "standard" and moved["department"] == "IT"


def test_an_unanswered_question_closes_the_request(client):
    start = db.utcnow() - timedelta(hours=config.AUTO_CLOSE_AFTER_HOURS + 1)
    with closing(db.connect()) as conn:
        row = services.create_request(conn, "A", "a@university.edu", MASHING, subject="Help",
                                      now=start, unclear=True)
    assert services.close_unanswered() == 1
    with closing(db.connect()) as conn:
        assert services.get_request(conn, row["id"])["status"] == "Resolved"


def test_unclear_texts_never_become_training_data(client, tmp_path, monkeypatch):
    with closing(db.connect()) as conn:
        for unclear, text in ((True, MASHING), (False, PORTAL)):
            row = services.create_request(conn, "A", "a@university.edu", text, subject="Help", unclear=unclear)
            services.update_request(conn, row, "Staff", status="Resolved")
    target = tmp_path / "feedback.csv"
    monkeypatch.setattr(export_feedback, "FEEDBACK_PATH", target)
    export_feedback.main()
    written = target.read_text(encoding="utf-8")
    assert PORTAL in written and MASHING not in written
