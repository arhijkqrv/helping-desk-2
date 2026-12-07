"""Shared test setup: a temporary database, no email, no LLM."""

import os
import tempfile
from contextlib import closing

# These must be set before the application is imported.
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="helpdesk-test-")
os.environ["DEMO_MODE"] = "true"
os.environ["OPENAI_API_KEY"] = ""
os.environ["SMTP_USER"] = ""
os.environ["SMTP_PASS"] = ""
os.environ["RATE_LIMIT_ENABLED"] = "true"
os.environ["ALLOWED_EMAIL_DOMAINS"] = ""
os.environ["CONFIDENCE_THRESHOLD"] = ""
# Deadlines in plain hours, so a test gives the same result on any day of the week;
# tests/test_working_days.py switches the real Monday-Friday week on.
os.environ["WORKING_DAYS"] = "mon,tue,wed,thu,fri,sat,sun"
os.environ["HOLIDAYS"] = ""
os.environ["WORK_HOURS"] = "00:00-24:00"     # every hour counts; tests/test_working_days.py sets 9:00-18:00
# the automatic actions run only when a test calls them, never in the middle of one
os.environ["AUTOMATIONS_IN_BACKGROUND"] = "false"
# no translation model: the tests decide themselves when it is "installed" (tests/test_translate.py)
os.environ["TRANSLATION_MODEL_DIR"] = os.path.join(os.environ["DATA_DIR"], "no-translation-model")
os.environ["SESSION_SECRET"] = ""
# TEST_WITH_TURSO=1 runs every test against a stand-in for Turso (tests/turso_server.py) instead of
# the database file, so the same tests check app/turso.py. Never the Turso of a .env file.
os.environ["TURSO_DATABASE_URL"] = os.environ["TURSO_AUTH_TOKEN"] = ""
if os.getenv("TEST_WITH_TURSO"):
    from tests.turso_server import TursoServer
    TURSO = TursoServer(os.path.join(os.environ["DATA_DIR"], "turso.sqlite3")).start()
    os.environ["TURSO_DATABASE_URL"], os.environ["TURSO_AUTH_TOKEN"] = TURSO.url, TURSO.token

import pytest
from fastapi.testclient import TestClient

from app import config, db, faq, routing, security
from app.main import app

_first_rows: dict[str, list[tuple]] = {}      # the accounts of a fresh start
STUDENT_PASSWORD = "a student password"


def demo_person(department: str, index: int = 0) -> dict:
    """A demo account of a department as {"name", "email", "password"}; "Admin" = the demo admin."""
    wanted = None if department == "Admin" else department
    people = [{"name": name, "email": email, "password": password}
              for name, email, unit, password in config.DEMO_STAFF if unit == wanted]
    return people[index]


def restore_accounts(conn) -> None:
    """Tests create accounts and change passwords: put the staff and student tables back
    as they were on the first start (the requests that point to them are deleted first)."""
    for table in ("staff", "students"):
        if table not in _first_rows:
            _first_rows[table] = [tuple(row) for row in conn.execute(f"SELECT * FROM {table}")]
            continue
        conn.execute(f"DELETE FROM {table}")
        if _first_rows[table]:
            marks = ", ".join("?" * len(_first_rows[table][0]))
            conn.executemany(f"INSERT INTO {table} VALUES ({marks})", _first_rows[table])


def use_database_file(monkeypatch, path) -> None:
    """For a test of a database file of its own (a fresh one, one of an older version): the
    file, also when TEST_WITH_TURSO runs the other tests on Turso."""
    monkeypatch.setattr(config, "DB_PATH", path)
    monkeypatch.setattr(config, "TURSO_DATABASE_URL", "")


def confirm_link(client, link: str):
    """Open the link of a confirmation letter, the way public/confirm-email.js does."""
    return client.post("/api/student/confirm", json={"token": link.split("#token=", 1)[1]})


def become_student(client, name: str = "Test Student", email: str = "student@university.edu",
                   password: str = STUDENT_PASSWORD) -> dict:
    """Create a student account (the first time) or sign in to it, in this browser. A new account
    is confirmed with the link the site shows in a demo without email (app/confirmations.py)."""
    response = client.post("/api/student/register",
                           json={"name": name, "email": email, "password": password, "consent": True})
    assert response.status_code == 200, response.text
    link = response.json().get("demoLink")
    if link:
        response = confirm_link(client, link)
    else:                                   # the account exists already: the same answer, then sign in
        response = client.post("/api/student/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def subject_of(problem: str) -> str:
    """A subject the way students write one: the first few words of the problem."""
    return " ".join(problem.split()[:5])


@pytest.fixture()
def client():
    """A browser-like client with an empty database."""
    security.limiter.reset()
    with TestClient(app) as test_client:
        with closing(db.connect()) as conn:
            conn.execute("DELETE FROM requests")          # events and messages go with them
            conn.execute("DELETE FROM notifications")
            conn.execute("DELETE FROM password_resets")
            conn.execute("DELETE FROM reply_templates")
            conn.execute("DELETE FROM faq_deflections")
            conn.execute("DELETE FROM faq_articles")
            restore_accounts(conn)
            db.seed_templates(conn)                        # back to the ready answers of a fresh start
            conn.execute("DELETE FROM routing_rules")       # back to the default routing rules
            conn.execute("DELETE FROM settings")
            conn.execute("UPDATE departments SET label = NULL")
            db.seed_routing(conn)
            conn.commit()
            routing.load(conn)
        faq.invalidate()
        yield test_client


@pytest.fixture()
def submit(client):
    """Send a request as a signed-in student and return the JSON answer. The student
    account is created on first use; a desk account signed in meanwhile does not matter."""
    signed_in_as = {"email": None}

    def send(problem: str, name: str = "Test Student", email: str = "student@university.edu",
             subject: str | None = None, details: str | None = None) -> dict:
        if signed_in_as["email"] != email.lower():
            become_student(client, name, email)
            signed_in_as["email"] = email.lower()
        response = client.post("/api/requests", json={
            "subject": subject or subject_of(problem), "problem": problem, "details": details})
        assert response.status_code == 200, response.text
        return response.json()
    return send


@pytest.fixture()
def login(client):
    """Sign in as a demo person: login("IT") is the first person of IT, login("IT", 1) the
    second, login("Admin") the admin. Returns the account as the server reports it."""
    def sign_in(department: str, index: int = 0) -> dict:
        person = demo_person(department, index)
        response = client.post("/api/auth/login",
                               json={"email": person["email"], "password": person["password"]})
        assert response.status_code == 200, response.text
        return response.json()
    return sign_in


def queue(client) -> list[dict]:
    return client.get("/api/department/requests").json()["requests"]
