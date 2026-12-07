"""Command-line helpers: demo data and the feedback loop."""

import csv
import sys
from contextlib import closing

from app import config, db, services
from ml import export_feedback
from scripts import seed_demo
from tests.conftest import demo_person


def test_demo_data_is_marked_and_never_emails(client, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["seed_demo"])
    seed_demo.main()
    with closing(db.connect()) as conn:
        total = conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0]
        demo = conn.execute("SELECT COUNT(*) FROM requests WHERE is_demo = 1").fetchone()[0]
        statuses = {row[0] for row in conn.execute("SELECT DISTINCT status FROM requests")}
        emails = conn.execute("SELECT COUNT(*) FROM notifications").fetchone()[0]
        answers = conn.execute("SELECT COUNT(*) FROM messages WHERE author = 'staff'").fetchone()[0]
        ratings = [row[0] for row in conn.execute("SELECT rating FROM requests WHERE rating IS NOT NULL")]
        waiting_overdue = conn.execute(
            "SELECT COUNT(*) FROM requests WHERE status = ? AND escalated_at IS NOT NULL AND waiting_since < escalated_at",
            (config.WAITING,)).fetchone()[0]
    assert total == demo > 100
    assert statuses == set(config.STATUSES)           # every status is there to look at
    assert emails == 0
    assert answers > 100 and len(ratings) > 30
    assert all(1 <= rating <= 5 for rating in ratings)
    assert waiting_overdue == 0                        # the clock is stopped while waiting
    with closing(db.connect()) as conn:
        owned, in_own_department = conn.execute(
            """SELECT COUNT(*), SUM(staff.department = requests.department)
               FROM requests JOIN staff ON staff.id = requests.assignee_id""").fetchone()
        people = conn.execute("SELECT COUNT(DISTINCT assignee_id) FROM requests").fetchone()[0]
    assert owned > 100 and owned == in_own_department  # the demo people own the work of their departments
    assert people == len(config.DEMO_STAFF) - 1        # everybody except the admin has something to show
    with closing(db.connect()) as conn:
        owned = conn.execute(
            """SELECT students.email, COUNT(*), SUM(requests.name = students.name), SUM(requests.subject IS NOT NULL)
               FROM requests JOIN students ON students.id = requests.student_id GROUP BY students.email""").fetchall()
        subjects = conn.execute("SELECT COUNT(*) FROM requests WHERE subject IS NULL OR subject = ''").fetchone()[0]
    # every demo student has requests for "My requests", under the student's own name
    assert {row[0] for row in owned} == {email for _, email, _ in config.DEMO_STUDENTS}
    assert all(count >= 2 and same_name == count == with_subject for _, count, same_name, with_subject in owned)
    assert subjects == 0                               # every demo request has a subject
    with closing(db.connect()) as conn:
        faq_answers = conn.execute("SELECT COUNT(*), SUM(is_demo), COUNT(DISTINCT language) FROM faq_articles").fetchone()
        solved = conn.execute("SELECT COUNT(*), SUM(is_demo) FROM faq_deflections").fetchone()
    assert tuple(faq_answers) == (36, 36, 3) and solved[0] == solved[1] > 0
    assert client.post("/api/faq/suggest", json={"text": "забыл пароль от портала"}).json()[0]["isDemo"]

    monkeypatch.setattr(sys, "argv", ["seed_demo", "--clear"])
    seed_demo.main()
    with closing(db.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM request_events").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM faq_articles").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM faq_deflections").fetchone()[0] == 0
    assert client.post("/api/faq/suggest", json={"text": "забыл пароль от портала"}).json() == []


def test_reset_gives_the_demo_people_their_passwords_back(client, login, monkeypatch):
    person = demo_person("IT")
    me = login("IT")
    client.post("/api/auth/password", json={"current": person["password"], "new": "a private password"})
    client.post("/api/auth/logout")
    login("Admin")
    client.patch(f"/api/staff/{me['id']}", json={"department": "Finance", "active": False})
    demo = {"email": person["email"], "password": person["password"]}
    assert client.post("/api/auth/login", json=demo).status_code == 401
    name, email, password = config.DEMO_STUDENTS[0]
    with closing(db.connect()) as conn:          # a demo student lost the demo password during a demo
        conn.execute("UPDATE students SET password_hash = 'changed', name = 'Renamed', is_demo = 0 WHERE email = ?", (email,))
        conn.commit()
    assert client.post("/api/student/login", json={"email": email, "password": password}).status_code == 401

    monkeypatch.setattr(sys, "argv", ["seed_demo", "--reset"])
    seed_demo.main()
    back = client.post("/api/auth/login", json=demo)
    assert back.status_code == 200 and back.json()["department"] == "IT"
    student = client.post("/api/student/login", json={"email": email, "password": password})
    assert student.status_code == 200 and student.json()["name"] == name
    assert len(client.get("/api/config").json()["demoAccounts"]) == len(config.DEMO_STAFF)


def test_feedback_export_uses_staff_corrections(client, tmp_path, monkeypatch):
    target = tmp_path / "feedback.csv"
    monkeypatch.setattr(export_feedback, "FEEDBACK_PATH", target)
    with closing(db.connect()) as conn:
        wrong = services.create_request(conn, "A", "a@university.edu", "I can't log in to the student portal")
        wrong, _ = services.update_request(conn, wrong, "IT", department="Finance")
        services.update_request(conn, wrong, "Finance", status="Resolved")
        services.create_request(conn, "B", "b@university.edu", "Still open, not exported yet")
        demo = services.create_request(conn, "C", "c@university.edu", "Demo request about Wi-Fi", is_demo=True)
        services.update_request(conn, demo, "IT", status="Resolved")

    export_feedback.main()
    with target.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 1
    assert rows[0]["text"] == "I can't log in to the student portal"
    assert rows[0]["category"] == "Finance"        # the corrected label, not the AI's first answer
