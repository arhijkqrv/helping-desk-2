"""Conversation inside a request, waiting for the student, rating, reopening,
ready answers, consent and the automatic actions around them."""

import sqlite3
from contextlib import closing
from datetime import timedelta

from app import config, db, services, workflow
from tests.conftest import demo_person, queue, use_database_file

PORTAL = "I can't log in to the student portal, the password reset link does not work"


def new_request(hours_ago: float = 0, text: str = PORTAL):
    """A request created some hours ago, straight in the database (lets a test control time)."""
    with closing(db.connect()) as conn:
        return services.create_request(conn, "Aida Test", "aida@university.edu", text,
                                       now=db.utcnow() - timedelta(hours=hours_ago), consent=True)


def reload(row):
    with closing(db.connect()) as conn:
        return services.get_request(conn, row["id"])


def emails(client, login) -> list[dict]:
    login("Admin")
    return client.get("/api/notifications").json()


# ---------------------------------------------------------------- conversation
def test_staff_answer_reaches_the_student(client, submit, login):
    code = submit(PORTAL)["trackingCode"]
    login("IT")
    request_id = queue(client)[0]["id"]

    sent = client.post(f"/api/department/requests/{request_id}/messages",
                       json={"body": "Please try the reset link once more."})
    assert sent.status_code == 200

    tracked = client.get(f"/api/track/{code}").json()
    assert tracked["status"] == "In Progress"                 # an answer means the work has started
    assert [(m["author"], m["name"], m["body"]) for m in tracked["messages"]] == [
        ("staff", "IT", "Please try the reset link once more.")]
    assert "IT answered" in [event["message"] for event in tracked["events"]]

    card = queue(client)[0]
    assert card["firstReplyAt"] and card["messageCount"] == 1 and not card["awaitingStaff"]
    subjects = [mail["subject"] for mail in emails(client, login)]
    assert any("New answer to your request" in subject for subject in subjects)


def test_internal_note_is_never_shown_to_the_student(client, submit, login):
    code = submit(PORTAL)["trackingCode"]
    login("IT")
    request_id = queue(client)[0]["id"]
    client.post(f"/api/department/requests/{request_id}/messages",
                json={"body": "Checked the logs: account is locked.", "internal": True})

    tracked = client.get(f"/api/track/{code}")
    assert tracked.json()["messages"] == [] and tracked.json()["status"] == "New"
    assert "account is locked" not in tracked.text and "Internal note" not in tracked.text

    notes = client.get(f"/api/department/requests/{request_id}/messages").json()
    assert [(n["internal"], n["name"]) for n in notes] == [(True, demo_person("IT")["name"])]
    assert queue(client)[0]["noteCount"] == 1 and queue(client)[0]["firstReplyAt"] is None
    assert all("New answer" not in mail["subject"] for mail in emails(client, login))


def test_student_answer_is_flagged_for_the_desk(client, submit, login):
    code = submit(PORTAL)["trackingCode"]
    answered = client.post(f"/api/track/{code}/messages", json={"body": "My login is aida.t"})
    assert answered.status_code == 200 and answered.json()["messages"][0]["author"] == "student"

    login("IT")
    data = client.get("/api/department/requests").json()
    assert data["requests"][0]["awaitingStaff"] and data["summary"]["awaitingStaff"] == 1
    request_id = data["requests"][0]["id"]
    client.post(f"/api/department/requests/{request_id}/messages", json={"body": "Thanks, fixed."})
    assert not queue(client)[0]["awaitingStaff"]
    assert any("The student answered" in mail["subject"] for mail in emails(client, login))


def test_messages_are_validated(client, submit, login):
    code = submit(PORTAL)["trackingCode"]
    assert client.post(f"/api/track/{code}/messages", json={"body": "   "}).status_code == 400
    assert client.post(f"/api/track/{code}/messages", json={"body": "x" * 5000}).status_code == 400
    assert client.post("/api/track/HD-AAAAA-BBBBB/messages", json={"body": "hello"}).status_code == 404
    login("IT")
    request_id = queue(client)[0]["id"]
    bad = client.post(f"/api/department/requests/{request_id}/messages", json={"body": "ok", "then": "delete"})
    assert bad.status_code == 400 and "follow-up" in bad.json()["error"]


def test_department_can_not_read_or_answer_foreign_requests(client, submit, login):
    submit(PORTAL)
    login("Admin")
    request_id = queue(client)[0]["id"]
    login("Finance")
    assert client.get(f"/api/department/requests/{request_id}/messages").status_code == 404
    assert client.post(f"/api/department/requests/{request_id}/messages", json={"body": "hi"}).status_code == 404
    client.post("/api/auth/logout")
    assert client.get(f"/api/department/requests/{request_id}/messages").status_code == 401


# ------------------------------------------------------- waiting for the student
def test_waiting_for_the_student_stops_the_deadline_clock(client):
    row = new_request(hours_ago=20)
    created = db.from_iso(row["created_at"])
    allowed = timedelta(hours=config.SLA_HOURS[row["priority"]])

    with closing(db.connect()) as conn:
        row, notices = services.staff_reply(conn, row, "IT", "What is your login?", then="wait",
                                            now=created + timedelta(hours=1))
    assert row["status"] == config.WAITING and row["waiting_since"] and notices == ["reply"]

    # long after the original deadline: not overdue, not escalated - the student has the ball
    much_later = created + allowed + timedelta(hours=10)
    assert not services.is_overdue(row, much_later)
    assert services.escalate_overdue(now=much_later) == 0

    with closing(db.connect()) as conn:
        row, notices = services.student_reply(conn, row, "It is aida.t", now=much_later)
    waited = much_later - (created + timedelta(hours=1))
    assert row["status"] == "In Progress" and notices == ["student_reply"]
    assert row["paused_seconds"] == int(waited.total_seconds())
    assert db.from_iso(row["due_at"]) == created + allowed + waited      # deadline moved by the waiting time

    assert not services.is_overdue(row, much_later + timedelta(hours=1))
    assert services.is_overdue(row, db.from_iso(row["due_at"]) + timedelta(minutes=1))


def test_silent_student_is_reminded_and_then_the_request_is_closed(client, login):
    row = new_request(hours_ago=1)
    asked = db.utcnow()
    with closing(db.connect()) as conn:
        services.staff_reply(conn, row, "IT", "What is your login?", then="wait", now=asked)

    remind, close = config.REMIND_STUDENT_AFTER_HOURS, config.AUTO_CLOSE_AFTER_HOURS
    assert services.remind_waiting_students(now=asked + timedelta(hours=remind - 1)) == 0
    assert services.remind_waiting_students(now=asked + timedelta(hours=remind + 1)) == 1
    assert services.remind_waiting_students(now=asked + timedelta(hours=remind + 2)) == 0     # only once
    assert services.close_unanswered(now=asked + timedelta(hours=close - 1)) == 0

    done = services.run_automations(now=asked + timedelta(hours=close + 1))
    assert done == {"escalated": 0, "reminded": 0, "closed": 1, "anonymised": 0}
    assert reload(row)["status"] == "Resolved"

    with closing(db.connect()) as conn:
        history = [e["message"] for e in conn.execute(
            "SELECT message FROM request_events WHERE request_id = ? ORDER BY id", (row["id"],))]
    assert any("Reminder sent" in line for line in history)
    assert any("Closed automatically" in line for line in history)
    subjects = [mail["subject"] for mail in emails(client, login)]
    assert any("waiting for your answer" in s for s in subjects) and any("was closed" in s for s in subjects)


def test_waiting_requests_are_counted_separately(client, submit, login):
    submit(PORTAL)
    login("IT")
    request_id = queue(client)[0]["id"]
    client.post(f"/api/department/requests/{request_id}/messages",
                json={"body": "Which browser do you use?", "then": "wait"})
    data = client.get("/api/department/requests").json()
    assert data["requests"][0]["status"] == config.WAITING and data["requests"][0]["waitingSince"]
    assert data["summary"]["waiting"] == 1 and data["summary"]["open"] == 1 and data["summary"]["overdue"] == 0
    assert client.get("/api/auth/me").json()["waitingStatus"] == config.WAITING


# ------------------------------------------------------------ rating and reopen
def test_student_rates_the_answer_once_after_resolution(client, submit, login):
    code = submit(PORTAL)["trackingCode"]
    early = client.post(f"/api/track/{code}/rating", json={"rating": 5})
    assert early.status_code == 400 and "after the request is resolved" in early.json()["error"]

    login("IT")
    request_id = queue(client)[0]["id"]
    client.post(f"/api/department/requests/{request_id}/messages",
                json={"body": "Your account is unlocked.", "then": "resolve"})
    tracked = client.get(f"/api/track/{code}").json()
    assert tracked["status"] == "Resolved" and tracked["canRate"] and tracked["canReopen"] and not tracked["canReply"]

    assert client.post(f"/api/track/{code}/rating", json={"rating": 6}).status_code == 400
    rated = client.post(f"/api/track/{code}/rating", json={"rating": 4, "comment": " Quick, thanks "}).json()
    assert rated["rating"] == 4 and not rated["canRate"]
    assert client.post(f"/api/track/{code}/rating", json={"rating": 1}).status_code == 400     # only once

    card = queue(client)[0]
    assert (card["rating"], card["ratingComment"]) == (4, "Quick, thanks")
    satisfaction = client.get("/api/analytics?days=7").json()["satisfaction"]
    assert satisfaction["ratings"] == 1 and satisfaction["average"] == 4.0
    assert satisfaction["satisfiedShare"] == 1.0 and satisfaction["responseRate"] == 1.0

    # one email for "answered and resolved", not two
    to_student = [m["subject"] for m in emails(client, login) if m["recipient"] == "student@university.edu"]
    assert sum("New answer" in s for s in to_student) == 1 and not any("is resolved" in s for s in to_student)


def test_low_ratings_are_listed_for_follow_up(client, submit, login):
    code = submit(PORTAL)["trackingCode"]
    login("IT")
    client.patch(f"/api/department/requests/{queue(client)[0]['id']}", json={"status": "Resolved"})
    client.post(f"/api/track/{code}/rating", json={"rating": 1, "comment": "Nobody answered me"})
    satisfaction = client.get("/api/analytics?days=7").json()["satisfaction"]
    assert satisfaction["satisfiedShare"] == 0.0
    assert [(low["rating"], low["comment"]) for low in satisfaction["lowRatings"]] == [(1, "Nobody answered me")]


def test_student_reopens_a_request_that_is_not_solved(client, submit, login):
    code = submit(PORTAL)["trackingCode"]
    login("IT")
    request_id = queue(client)[0]["id"]
    client.patch(f"/api/department/requests/{request_id}", json={"status": "Resolved"})
    client.post(f"/api/track/{code}/rating", json={"rating": 2})

    closed = client.post(f"/api/track/{code}/messages", json={"body": "Still broken"})
    assert closed.status_code == 400 and "not solved" in closed.json()["error"]
    assert client.post(f"/api/track/{code}/reopen", json={"body": ""}).status_code == 400    # must say why

    reopened = client.post(f"/api/track/{code}/reopen", json={"body": "I still can not log in."}).json()
    assert reopened["status"] == "In Progress" and reopened["rating"] is None and reopened["canReply"]
    assert reopened["messages"][-1]["body"] == "I still can not log in."

    card = queue(client)[0]
    assert card["reopenedCount"] == 1 and card["awaitingStaff"] and card["resolvedAt"] is None
    assert client.get("/api/analytics?days=7").json()["satisfaction"]["reopened"] == 1
    assert any("reopened the request" in mail["subject"] for mail in emails(client, login))


def test_reopening_has_a_time_limit_and_moves_the_deadline(client):
    row = new_request(hours_ago=60)
    created = db.from_iso(row["created_at"])
    allowed = timedelta(hours=config.SLA_HOURS[row["priority"]])
    resolved_at = created + timedelta(hours=5)
    with closing(db.connect()) as conn:
        row, _ = services.update_request(conn, row, "IT", status="Resolved", now=resolved_at)

        too_late = resolved_at + timedelta(days=config.REOPEN_WINDOW_DAYS + 1)
        try:
            services.reopen_request(conn, row, "Too late", now=too_late)
            raise AssertionError("reopening after the window must be refused")
        except ValueError as problem:
            assert "send a new request" in str(problem)

        reopened_at = resolved_at + timedelta(hours=48)
        row, notices = services.reopen_request(conn, row, "Not solved", now=reopened_at)
    assert notices == ["reopened"] and row["status"] == "In Progress" and row["reopened_count"] == 1
    # the two days the request was closed do not count against the desk
    assert db.from_iso(row["due_at"]) == created + allowed + timedelta(hours=48)


# ---------------------------------------------------------------- ready answers
def test_ready_answers_per_department(client, login):
    login("IT")
    common = client.get("/api/templates").json()
    assert len(common) == len(config.TEMPLATE_SEED) and all(t["common"] for t in common)
    assert {t["language"] for t in common} == set(config.LANGUAGES)

    own = client.post("/api/templates", json={"title": "VPN guide", "language": "en",
                                              "body": "Hello {name}, here is how to set up the VPN..."}).json()
    assert own["department"] == "IT" and not own["common"]
    assert client.post("/api/templates", json={"title": "x", "language": "en", "body": "y", "common": True}).status_code == 403
    assert client.post("/api/templates", json={"title": " ", "language": "en", "body": "y"}).status_code == 400
    assert client.post("/api/templates", json={"title": "x", "language": "de", "body": "y"}).status_code == 400

    login("Finance")
    assert own["id"] not in [t["id"] for t in client.get("/api/templates").json()]     # not their template
    assert client.delete(f"/api/templates/{own['id']}").status_code == 404

    login("Admin")
    assert own["id"] in [t["id"] for t in client.get("/api/templates").json()]
    shared = client.post("/api/templates", json={"title": "Holiday hours", "language": "en",
                                                 "body": "The desk is closed on holidays."}).json()
    assert shared["common"]

    login("IT")
    ids = [t["id"] for t in client.get("/api/templates").json()]
    assert own["id"] in ids and shared["id"] in ids
    assert client.delete(f"/api/templates/{shared['id']}").status_code == 404           # only the admin can
    assert client.delete(f"/api/templates/{own['id']}").json() == {"success": True}
    assert own["id"] not in [t["id"] for t in client.get("/api/templates").json()]


def test_a_template_is_corrected_without_deleting_it(client, login):
    """Audit #25: a typo in a template used to mean deleting it and writing it again."""
    login("IT")
    own = client.post("/api/templates", json={"title": "VPN gude", "language": "en", "body": "Helo {name}"}).json()
    fixed = client.put(f"/api/templates/{own['id']}", json={"title": "VPN guide", "language": "en",
                                                            "body": "Hello {name}"})
    assert fixed.status_code == 200
    assert (fixed.json()["title"], fixed.json()["body"], fixed.json()["department"]) == ("VPN guide", "Hello {name}", "IT")
    assert client.put(f"/api/templates/{own['id']}", json={"title": " ", "language": "en", "body": "x"}).status_code == 400
    common = next(t for t in client.get("/api/templates").json() if t["common"])
    assert client.put(f"/api/templates/{common['id']}", json={"title": "x", "language": "en", "body": "y"}).status_code == 404

    login("Finance")
    assert client.put(f"/api/templates/{own['id']}", json={"title": "x", "language": "en", "body": "y"}).status_code == 404
    login("Admin")
    renamed = client.put(f"/api/templates/{own['id']}", json={"title": "VPN, step by step", "language": "en",
                                                               "body": "Hello {name}"}).json()
    assert renamed["title"] == "VPN, step by step" and renamed["department"] == "IT"     # it stays IT's template


# ---------------------------------------------------------------------- privacy
def test_consent_is_recorded_with_the_request(client, submit):
    """Consent is given once, when the account is created; every request keeps that moment."""
    submit(PORTAL)
    with closing(db.connect()) as conn:
        row = conn.execute("""SELECT requests.consent_at, students.consent_at AS given
                              FROM requests JOIN students ON students.id = requests.student_id""").fetchone()
    assert row["consent_at"] and row["consent_at"] == row["given"]


def test_personal_data_is_removed_after_the_retention_period(client, monkeypatch):
    row = new_request(hours_ago=24 * 400)
    created = db.from_iso(row["created_at"])
    with closing(db.connect()) as conn:
        row, _ = services.staff_reply(conn, row, "IT", "Fixed.", then="resolve", now=created + timedelta(hours=2))
        services.rate_request(conn, row, 5, "Thanks from Aida", now=created + timedelta(hours=3))
    recent = new_request(hours_ago=3)
    with closing(db.connect()) as conn:
        services.update_request(conn, recent, "IT", status="Resolved")

    assert services.remove_old_personal_data() == 1          # only the old one
    assert services.remove_old_personal_data() == 0
    old = reload(row)
    assert (old["name"], old["student_email"], old["problem"]) == ("Removed", "", services.REMOVED_TEXT)
    assert old["rating"] == 5 and old["rating_comment"] is None      # the number stays, the words go
    with closing(db.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM messages WHERE request_id = ?", (row["id"],)).fetchone()[0] == 0
    assert reload(recent)["name"] == "Aida Test"

    tracked = client.get(f"/api/track/{old['tracking_code']}").json()
    assert not tracked["canRate"] and not tracked["canReopen"] and "Aida" not in str(tracked)

    monkeypatch.setattr(config, "RETENTION_DAYS", 0)          # 0 = keep forever
    with closing(db.connect()) as conn:
        conn.execute("UPDATE requests SET resolved_at = ? WHERE id = ?",
                     (db.to_iso(db.utcnow() - timedelta(days=900)), recent["id"]))
        conn.commit()
    assert services.remove_old_personal_data() == 0


# --------------------------------------------------------------------- upgrades
def test_database_of_the_first_version_is_upgraded_without_losing_data(tmp_path, monkeypatch):
    old_file = tmp_path / "old.sqlite3"
    with closing(sqlite3.connect(old_file)) as conn:
        conn.executescript(db.SCHEMA)                         # tables as they were ...
        conn.executescript("DROP TABLE messages; DROP TABLE reply_templates;")   # ... before conversations
        conn.execute(
            """INSERT INTO requests (tracking_code, name, student_email, problem, language, category,
                   priority, department, workflow, ai_category, ai_priority, ai_confidence, created_at, due_at)
               VALUES ('HD-OLDOL-DOLDO', 'Old Student', 'old@university.edu', 'An old request', 'en', 'IT',
                       'Medium', 'IT', 'standard', 'IT', 'Medium', 0.9, '2026-10-01T08:00:00Z', '2026-10-04T08:00:00Z')""")
        conn.commit()
        assert "rating" not in [c[1] for c in conn.execute("PRAGMA table_info(requests)")]

    use_database_file(monkeypatch, old_file)
    db.init_db()
    db.init_db()                                              # starting twice changes nothing
    with closing(db.connect()) as conn:
        row = conn.execute("SELECT * FROM requests").fetchone()
        assert row["name"] == "Old Student" and row["paused_seconds"] == 0 and row["rating"] is None
        assert conn.execute("SELECT COUNT(*) FROM reply_templates").fetchone()[0] == len(config.TEMPLATE_SEED)
        assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0
        # the old request works with the new features
        row, _ = services.staff_reply(conn, row, "IT", "Hello", then="wait")
        assert row["status"] == config.WAITING and workflow.find_overdue(conn, db.to_iso(db.utcnow())) == []
