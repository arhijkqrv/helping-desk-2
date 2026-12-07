"""A new answer of the department is marked for the student: "My requests (1)" in the menu and
"New answer" on the request, until the student opens it (stage 2 of the audit plan, audit #20)."""

from contextlib import closing

from app import db
from tests.conftest import queue

PORTAL = "I can't log in to the student portal, the password reset link does not work"


def unread(client) -> int:
    return client.get("/api/student/me").json()["unreadAnswers"]


def test_a_new_answer_is_marked_until_the_student_opens_the_request(client, submit, login):
    code = submit(PORTAL)["trackingCode"]
    assert unread(client) == 0                                   # the student's own request is not news
    login("IT")
    request_id = queue(client)[0]["id"]
    client.post(f"/api/department/requests/{request_id}/messages", json={"body": "Checked the logs.", "internal": True})
    assert unread(client) == 0                                   # an internal note is never seen by the student
    client.post(f"/api/department/requests/{request_id}/messages", json={"body": "Please try again now."})
    assert unread(client) == 1
    assert [line["unread"] for line in client.get("/api/student/requests").json()] == [True]

    assert client.get(f"/api/track/{code}").status_code == 200    # the student opens the request
    assert unread(client) == 0
    assert [line["unread"] for line in client.get("/api/student/requests").json()] == [False]


def seen(request_id: int) -> int | None:
    with closing(db.connect()) as conn:
        return conn.execute("SELECT student_seen_message FROM requests WHERE id = ?", (request_id,)).fetchone()[0]


def test_only_the_owner_reading_the_request_counts(client, submit, login):
    code = submit(PORTAL)["trackingCode"]
    login("IT")
    request_id = queue(client)[0]["id"]
    client.post(f"/api/department/requests/{request_id}/messages", json={"body": "Please try again now."})
    client.post("/api/student/logout")
    assert client.get(f"/api/track/{code}").status_code == 401   # signed out: nothing is marked as read
    assert seen(request_id) == 0


def test_the_automatic_question_of_an_unclear_request_is_not_news(client):
    from tests.conftest import become_student
    become_student(client)
    client.post("/api/requests", json={"subject": "asdf", "problem": "qwrtzp xcvbnm lkjhgf", "sendUnclear": True})
    assert unread(client) == 0


def test_requests_from_before_the_marks_count_as_read(client, submit, login):
    submit(PORTAL)
    login("IT")
    request_id = queue(client)[0]["id"]
    client.post(f"/api/department/requests/{request_id}/messages", json={"body": "An answer from long ago."})
    with closing(db.connect()) as conn:
        conn.execute("UPDATE requests SET student_seen_message = NULL")
        conn.commit()
    db.init_db()                                                 # the next start of the site
    assert seen(request_id) > 0 and unread(client) == 0
