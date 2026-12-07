"""Student accounts and the request form: user story 1 and the privacy rule of story 4.

The tests are named after the QA scenarios of the team's user-story file:
US1-1 submit a valid request, US1-2 required field validation, US1-3 request
persistence; US4-1 track request status, US4-2 status history, US4-3 administrator
analytics, and the story 4 rule "students can view only their own requests".
"""

from contextlib import closing
from datetime import timedelta

from fastapi.testclient import TestClient

from app import config, db, services
from app.main import app
from tests.conftest import STUDENT_PASSWORD, become_student, queue

WIFI = "The Wi-Fi in the library does not work on my laptop since Monday"
REFUND = "I paid the tuition fee twice this semester and I need a refund of the second payment"
VAGUE = "Подскажите, пожалуйста, что делать, ничего не получается"


def stored_requests() -> int:
    with closing(db.connect()) as conn:
        return conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0]


# --------------------------------------------------------------- user story 1
def test_us1_1_signed_in_student_sends_a_request_and_gets_an_id(client):
    become_student(client, "Aida Test", "aida@university.edu")
    sent = client.post("/api/requests", json={
        "subject": "Wi-Fi in the library", "problem": WIFI, "details": "Reading hall, 2nd floor"})
    assert sent.status_code == 200
    data = sent.json()
    assert data["success"] and data["trackingCode"].startswith("HD-")          # the unique request ID
    assert (data["subject"], data["details"], data["status"]) == (
        "Wi-Fi in the library", "Reading hall, 2nd floor", "New")
    # the confirmation page reads the same request back
    assert client.get(f"/api/track/{data['trackingCode']}").json()["trackingCode"] == data["trackingCode"]
    # IDs never repeat
    codes = {client.post("/api/requests", json={"subject": f"Question {n}", "problem": WIFI}).json()["trackingCode"]
             for n in range(5)}
    assert len(codes) == 5 and data["trackingCode"] not in codes


def test_us1_1_only_a_signed_in_student_can_send_a_request(client):
    refused = client.post("/api/requests", json={"subject": "Wi-Fi", "problem": WIFI})
    assert refused.status_code == 401 and "sign in" in refused.json()["error"]
    assert stored_requests() == 0


def test_us1_2_the_missing_field_is_named_and_nothing_is_stored(client):
    become_student(client)
    for body, field in [({"problem": WIFI}, "subject"), ({"subject": "Wi-Fi"}, "problem"),
                        ({"subject": "  ", "problem": WIFI}, "subject"),
                        ({"subject": "Wi-Fi", "problem": " "}, "problem")]:
        response = client.post("/api/requests", json=body)
        assert response.status_code == 400 and response.json()["field"] == field, (body, response.text)
    assert stored_requests() == 0


def test_us1_3_a_new_request_appears_in_my_requests(client, submit):
    first = submit("I can't log in to the student portal, the password reset link does not work",
                   subject="Portal password")
    second = submit(WIFI, subject="Wi-Fi in the library")
    listed = client.get("/api/student/requests").json()
    assert [(item["trackingCode"], item["subject"], item["status"]) for item in listed] == [
        (second["trackingCode"], "Wi-Fi in the library", "New"),          # newest first
        (first["trackingCode"], "Portal password", "New")]


def test_us1_the_text_is_stored_as_written(client, submit, login):
    """US1 constraint: the request is stored without changing its original meaning."""
    problem = "Не пришла стипендия в этом месяце, хотя у всех уже есть.\nПроверьте, пожалуйста!"
    submit(problem, subject="Стипендия", details="Группа ИС-21, договор №123")
    with closing(db.connect()) as conn:
        row = conn.execute("SELECT subject, problem, details FROM requests").fetchone()
    assert tuple(row) == ("Стипендия", problem, "Группа ИС-21, договор №123")

    login("Finance")                                   # staff see all three
    card = queue(client)[0]
    assert (card["title"], card["problem"], card["details"], card["hasAccount"]) == (
        "Стипендия", problem, "Группа ИС-21, договор №123", True)


def test_the_ai_reads_the_subject_too(client, submit):
    vague = submit(VAGUE, subject="Помогите")
    clear = submit(VAGUE, subject="Оплата за обучение")
    assert vague["needsReview"]                        # the text alone says nothing about the topic
    assert clear["category"] == "Finance" and not clear["needsReview"]


# --------------------------------------------------------------- user story 4
def test_us4_1_the_student_sees_the_status_and_the_basic_information(client, submit):
    """Given an existing request, when the student opens its details, then the page shows the
    current status and the basic information of the request."""
    sent = submit(WIFI, subject="Wi-Fi in the library", details="Reading hall, 2nd floor")
    details = client.get(f"/api/track/{sent['trackingCode']}").json()
    assert details["status"] == "New"
    assert (details["trackingCode"], details["subject"], details["problem"], details["details"]) == (
        sent["trackingCode"], "Wi-Fi in the library", WIFI, "Reading hall, 2nd floor")
    assert details["departmentLabel"] == "IT" and details["createdAt"] and details["dueAt"]
    # the same status in the list of the student's requests
    listed = client.get("/api/student/requests").json()
    assert [(item["trackingCode"], item["status"]) for item in listed] == [(sent["trackingCode"], "New")]


def test_us4_2_a_status_change_is_stored_and_recorded_in_the_history(client, submit, login):
    """Given a request, when a staff member updates its status, then the new status is stored and
    the history records the change: who, what and when."""
    code = submit(WIFI)["trackingCode"]
    staff = login("IT")
    request_id = queue(client)[0]["id"]
    for status in ("In Progress", "Waiting for student", "Resolved"):
        changed = client.patch(f"/api/department/requests/{request_id}", json={"status": status})
        assert changed.status_code == 200 and changed.json()["request"]["status"] == status
    with closing(db.connect()) as conn:
        stored = conn.execute("SELECT status, resolved_at FROM requests WHERE id = ?", (request_id,)).fetchone()
    assert stored["status"] == "Resolved" and stored["resolved_at"]

    changes = ["IT started working on it", "IT is waiting for the student's answer", "Request resolved"]
    student_history = client.get(f"/api/track/{code}").json()["events"]
    assert [event["message"] for event in student_history][-3:] == changes
    desk_history = [e for e in client.get(f"/api/department/requests/{request_id}/events").json() if e["kind"] == "status"]
    assert [(e["message"], e["actor"]) for e in desk_history] == [(m, staff["name"]) for m in changes]
    assert all(e["at"] for e in desk_history)
    # an invalid status is refused and changes nothing
    assert client.patch(f"/api/department/requests/{request_id}", json={"status": "Done"}).status_code == 400
    assert client.get(f"/api/track/{code}").json()["status"] == "Resolved"


def test_us4_3_the_administrator_sees_volume_categories_priorities_and_statuses(client, submit, login):
    """Given the administrator, when they open analytics, then they see the number of requests and
    their split by category, priority and status, counted from the stored requests as they are now."""
    submit(WIFI)
    submit(REFUND)
    login("IT")
    client.patch(f"/api/department/requests/{queue(client)[0]['id']}", json={"status": "Resolved"})

    def split(stats: dict, part: str) -> dict:
        return {row["label"]: row["count"] for row in stats[part]}

    login("Admin")
    stats = client.get("/api/analytics?days=30").json()
    assert stats["totals"]["total"] == 2 and stats["totals"]["open"] == 1 and stats["totals"]["resolved"] == 1
    assert split(stats, "byCategory") == {"Academic": 0, "Finance": 1, "IT": 1, "Student Affairs": 0,
                                          "Accommodation": 0, "Other": 0}
    assert list(split(stats, "byPriority")) == config.PRIORITIES and sum(split(stats, "byPriority").values()) == 2
    assert split(stats, "byStatus") == {"New": 1, "In Progress": 0, "Waiting for student": 0, "Resolved": 1}

    # the numbers follow the records: a change shows at the next look
    login("Finance")
    client.patch(f"/api/department/requests/{queue(client)[0]['id']}", json={"status": "In Progress"})
    login("Admin")
    assert split(client.get("/api/analytics?days=30").json(), "byStatus") == {
        "New": 0, "In Progress": 1, "Waiting for student": 0, "Resolved": 1}
    # only staff open analytics
    assert TestClient(app).get("/api/analytics").status_code == 401


def test_us4_a_student_sees_only_own_requests(client, submit):
    code = submit(WIFI, name="Aida Test", email="aida@university.edu")["trackingCode"]

    other = TestClient(app)                            # another student in another browser
    become_student(other, "Bob Other", "bob@university.edu")
    assert other.get("/api/student/requests").json() == []
    for response in (other.get(f"/api/track/{code}"),
                     other.post(f"/api/track/{code}/messages", json={"body": "hi"}),
                     other.post(f"/api/track/{code}/rating", json={"rating": 1}),
                     other.post(f"/api/track/{code}/reopen", json={"body": "not solved"})):
        # the same answer as for a code that does not exist
        assert response.status_code == 404 and "could not find" in response.json()["error"]

    stranger = TestClient(app)                         # nobody signed in: asked to sign in
    assert stranger.get(f"/api/track/{code}").status_code == 401
    assert stranger.get("/api/student/requests").status_code == 401
    assert client.get(f"/api/track/{code}").status_code == 200      # the owner still sees it


def test_requests_sent_before_student_accounts_still_open_with_their_code(client):
    with closing(db.connect()) as conn:
        old = services.create_request(conn, "Old Student", "old@university.edu", WIFI, consent=True)
    stranger = TestClient(app)
    assert stranger.get(f"/api/track/{old['tracking_code']}").json()["status"] == "New"


# ---------------------------------------------------------------- the account
def test_registration_rules(client, monkeypatch):
    good = {"name": "Aida Test", "email": "aida@university.edu", "password": STUDENT_PASSWORD, "consent": True}
    for change, word in [({"consent": False}, "agree"), ({"password": "short"}, "at least"),
                         ({"email": "not an email"}, "valid email"), ({"name": " "}, "name")]:
        response = client.post("/api/student/register", json={**good, **change})
        assert response.status_code == 400 and word in response.json()["error"], change
    no_consent_field = {key: value for key, value in good.items() if key != "consent"}
    assert "agree" in client.post("/api/student/register", json=no_consent_field).json()["error"]

    created = client.post("/api/student/register", json={**good, "email": "Aida@University.EDU"})
    assert created.status_code == 200 and created.json()["email"] == "aida@university.edu"
    # a taken email gets the same answer, "check your email" (app/confirmations.py, audit #36)
    again = client.post("/api/student/register", json=good)
    assert again.status_code == 200 and again.json()["checkEmail"] and set(again.json()) == set(created.json())

    monkeypatch.setattr(config, "ALLOWED_EMAIL_DOMAINS", ["university.edu"])
    outside = client.post("/api/student/register", json={**good, "email": "aida@gmail.com"})
    assert "university email" in outside.json()["error"]
    with closing(db.connect()) as conn:
        stored = conn.execute("SELECT password_hash FROM students WHERE email = 'aida@university.edu'").fetchone()[0]
    assert STUDENT_PASSWORD not in stored and stored.startswith("pbkdf2_sha256$")


def test_student_sign_in_and_out(client):
    become_student(client, "Aida Test", "aida@university.edu")       # registers and signs in
    client.post("/api/student/logout")
    assert client.get("/api/student/me").json() == {"loggedIn": False}
    wrong = client.post("/api/student/login", json={"email": "aida@university.edu", "password": "wrong password"})
    unknown = client.post("/api/student/login", json={"email": "nobody@university.edu", "password": "x"})
    assert wrong.status_code == unknown.status_code == 401 and wrong.json() == unknown.json()
    right = client.post("/api/student/login", json={"email": "AIDA@university.edu", "password": STUDENT_PASSWORD})
    assert right.status_code == 200
    me = client.get("/api/student/me").json()
    assert me["loggedIn"] and me["name"] == "Aida Test"


def test_student_and_desk_sign_ins_do_not_mix(client, submit, login):
    code = submit(WIFI)["trackingCode"]
    login("IT")                                        # a desk account in the same browser
    assert client.get("/api/student/me").json()["loggedIn"] and client.get("/api/auth/me").json()["loggedIn"]
    client.post("/api/auth/logout")                    # leaving the desk keeps the student signed in
    assert client.get(f"/api/track/{code}").status_code == 200
    login("IT")
    client.post("/api/student/logout")                 # and the other way round
    assert client.get("/api/department/requests").status_code == 200
    assert client.get(f"/api/track/{code}").status_code == 401        # staff do not get the student's view


def test_demo_students_work_only_in_demo_mode(client, monkeypatch):
    person = client.get("/api/config").json()["demoStudents"][0]
    credentials = {"email": person["email"], "password": person["password"]}
    assert client.post("/api/student/login", json=credentials).status_code == 200
    monkeypatch.setattr(config, "DEMO_MODE", False)
    assert client.get("/api/student/me").json()["loggedIn"] is False   # at once, also when signed in
    assert client.post("/api/student/login", json=credentials).status_code == 401


def test_subject_and_details_are_removed_after_the_retention_period(client, submit):
    submit(WIFI, subject="Wi-Fi in the library", details="Reading hall, 2nd floor")
    long_ago = db.to_iso(db.utcnow() - timedelta(days=config.RETENTION_DAYS + 1))
    with closing(db.connect()) as conn:
        conn.execute("UPDATE requests SET status = 'Resolved', resolved_at = ?", (long_ago,))
        conn.commit()
    assert services.remove_old_personal_data() == 1
    with closing(db.connect()) as conn:
        row = conn.execute("SELECT name, subject, details FROM requests").fetchone()
    assert tuple(row) == ("Removed", None, None)
