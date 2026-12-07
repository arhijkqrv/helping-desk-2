"""A new student account works after the link from the confirmation letter is opened, and
"register" answers the same for a taken email (task 3.2 of the audit, issue #36)."""

import sqlite3
from contextlib import closing

from app import config, confirmations, db, students
from tests.conftest import STUDENT_PASSWORD, become_student, confirm_link

AIDA = {"name": "Aida Test", "email": "aida@university.edu", "password": STUDENT_PASSWORD, "consent": True}


def register(client, **change):
    response = client.post("/api/student/register", json={**AIDA, **change})
    assert response.status_code == 200, response.text
    return response.json()


def sign_in(client, password: str = STUDENT_PASSWORD):
    return client.post("/api/student/login", json={"email": AIDA["email"], "password": password})


def letters(subject: str) -> list[sqlite3.Row]:
    with closing(db.connect()) as conn:
        return conn.execute("SELECT * FROM notifications WHERE subject LIKE ?", (f"%{subject}%",)).fetchall()


def test_the_account_works_only_after_the_link(client):
    sent = register(client)
    assert sent["checkEmail"] and sent["email"] == AIDA["email"] and sent["hours"] == config.CONFIRMATION_HOURS
    assert client.get("/api/student/me").json() == {"loggedIn": False}       # not signed in yet

    refused = sign_in(client)
    assert refused.status_code == 403 and refused.json()["code"] == "email_not_confirmed"
    assert AIDA["email"] in refused.json()["error"]
    assert client.post("/api/student/login", json={"email": AIDA["email"], "password": "wrong password"}).status_code == 401

    # the letter went to the address; the log keeps it without the link
    letter = letters("Confirm your email")[-1]
    assert letter["recipient"] == AIDA["email"] and "token=" not in letter["body"]

    opened = confirm_link(client, sent["demoLink"])
    assert opened.status_code == 200 and opened.json()["email"] == AIDA["email"]
    assert client.get("/api/student/me").json()["loggedIn"]                    # the link signs in
    client.post("/api/student/logout")
    assert sign_in(client).status_code == 200
    # the link works once
    again = confirm_link(client, sent["demoLink"])
    assert again.status_code == 400 and again.json()["error"] == confirmations.DEAD_LINK


def test_a_taken_email_gets_the_same_answer(client):
    become_student(client, AIDA["name"], AIDA["email"])
    client.post("/api/student/logout")
    taken = register(client, name="Somebody Else", password="another long password")
    free = register(client, email="dana@university.edu")
    assert set(taken) == set(free) and taken["checkEmail"] and taken["email"] == AIDA["email"]
    # the owner hears that somebody tried; the account and its password stay as they were
    assert letters("You already have an account")[-1]["recipient"] == AIDA["email"]
    assert sign_in(client).status_code == 200
    assert client.get("/api/student/me").json()["name"] == AIDA["name"]


def test_somebody_who_registers_first_can_not_choose_the_owners_password(client):
    first = register(client, name="Not Aida", password="the password of a stranger")
    owners = register(client)                                       # the owner registers later
    assert confirm_link(client, owners["demoLink"]).status_code == 200
    client.post("/api/student/logout")
    assert sign_in(client).status_code == 200                                     # the owner's password
    assert client.get("/api/student/me").json()["name"] == AIDA["name"]
    client.post("/api/student/logout")
    assert sign_in(client, "the password of a stranger").status_code == 401
    assert confirm_link(client, first["demoLink"]).status_code == 400              # the other link is dead


def test_an_old_link_does_not_work_and_a_new_one_can_be_asked(client):
    sent = register(client)
    with closing(db.connect()) as conn:
        conn.execute("UPDATE email_confirmations SET expires_at = '2020-01-01T00:00:00Z'")
        conn.commit()
    assert confirm_link(client, sent["demoLink"]).status_code == 400

    again = client.post("/api/student/confirm/resend", json={"email": AIDA["email"]}).json()
    unknown = client.post("/api/student/confirm/resend", json={"email": "nobody@university.edu"}).json()
    assert set(again) == set(unknown) and unknown["demoLink"] is None          # the same answer
    assert confirm_link(client, again["demoLink"]).status_code == 200
    # a confirmed account gets no link any more
    assert client.post("/api/student/confirm/resend", json={"email": AIDA["email"]}).json()["demoLink"] is None


def test_without_email_and_demo_mode_a_new_account_works_at_once(client, monkeypatch):
    monkeypatch.setattr(config, "DEMO_MODE", False)
    monkeypatch.setattr(config, "EMAIL_ENABLED", False)
    created = register(client)
    assert "checkEmail" not in created and created["email"] == AIDA["email"]
    assert client.get("/api/student/me").json()["loggedIn"]


def test_google_confirms_the_address_and_drops_the_unconfirmed_password(client):
    register(client, password="the password of a stranger")
    with closing(db.connect()) as conn:
        row = confirmations.confirm_with_google(conn, students.find_by_email(conn, AIDA["email"]))
    assert confirmations.confirmed(row)
    assert sign_in(client, "the password of a stranger").status_code == 401


def test_accounts_from_before_the_check_count_as_confirmed():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE students (id INTEGER PRIMARY KEY, created_at TEXT NOT NULL)")
    conn.execute("INSERT INTO students (created_at) VALUES ('2026-09-01T10:00:00Z')")
    db.add_email_confirmation(conn)
    conn.execute("INSERT INTO students (created_at) VALUES ('2026-11-07T10:00:00Z')")   # a new, unconfirmed one
    db.add_email_confirmation(conn)                                                     # the next start
    assert [row[0] for row in conn.execute("SELECT email_confirmed_at FROM students ORDER BY id")] == [
        "2026-09-01T10:00:00Z", None]
