"""Start-up behaviour: departments, the first accounts, settings from .env, API docs."""

import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

from app import config, db
from app.security import hash_password, verify_password
from tests.conftest import demo_person

ROOT = Path(__file__).resolve().parent.parent


def test_passwords_are_stored_hashed():
    stored = hash_password("Secret123!")
    assert "Secret123!" not in stored and stored.startswith("pbkdf2_sha256$")
    assert verify_password("Secret123!", stored)
    assert not verify_password("secret123!", stored)
    assert not verify_password("Secret123!", "not-a-hash")


def test_department_email_follows_the_env_file(client, monkeypatch):
    # In the first version the email was written once and never updated again.
    monkeypatch.setenv("IT_EMAIL", "new-it-desk@university.edu")
    db.init_db()
    with closing(db.connect()) as conn:
        row = conn.execute("SELECT email FROM departments WHERE name = 'IT'").fetchone()
    assert row["email"] == "new-it-desk@university.edu"

    monkeypatch.delenv("IT_EMAIL")
    db.init_db()      # back to the default so other tests are not affected
    with closing(db.connect()) as conn:
        assert conn.execute("SELECT email FROM departments WHERE name = 'IT'").fetchone()["email"] == "it@example.com"


def test_demo_people_exist_only_in_demo_mode(client, login, monkeypatch):
    with closing(db.connect()) as conn:
        rows = conn.execute("SELECT * FROM staff").fetchall()
    assert len(rows) == len(config.DEMO_STAFF) and all(row["is_demo"] for row in rows)
    assert sum(row["is_admin"] for row in rows) == 1
    for name in config.DEPARTMENTS:                            # every department has two people
        assert sum(row["department"] == name for row in rows) == 2

    login("IT")
    assert client.get("/api/department/requests").status_code == 200
    monkeypatch.setattr(config, "DEMO_MODE", False)
    # the well-known passwords stop working at once, also for somebody who is signed in
    assert client.get("/api/department/requests").status_code == 401
    person = demo_person("IT")
    refused = client.post("/api/auth/login", json={"email": person["email"], "password": person["password"]})
    assert refused.status_code == 401


def test_d07_demo_mode_is_on_by_itself_only_on_this_computer():
    """Defect D-07 of docs/defect-log.md: a site put online without DEMO_MODE in .env showed the
    demo passwords and put password-reset links on the page. Without the line, demo mode now
    follows BASE_URL: on for this computer (the defense), off for any other address."""
    def demo_mode(base_url: str) -> str:
        settings = {**os.environ, "BASE_URL": base_url, "DEMO_MODE": ""}
        started = subprocess.run([sys.executable, "-c", "from app import config; print(config.DEMO_MODE)"],
                                 cwd=ROOT, env=settings, capture_output=True, text=True, check=True)
        return started.stdout.strip()

    assert demo_mode("http://localhost:3000") == "True"
    assert demo_mode("http://127.0.0.1:3000") == "True"
    assert demo_mode("https://helpdesk.sdu.edu.kz") == "False"
    assert demo_mode("http://localhost.example.com") == "False"      # only looks like this computer


def test_first_admin_outside_demo_mode(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "fresh.sqlite3")
    monkeypatch.setattr(config, "DEMO_MODE", False)
    db.init_db()
    printed = capsys.readouterr().out
    with closing(db.connect()) as conn:
        rows = conn.execute("SELECT * FROM staff").fetchall()
        departments = {row["name"] for row in conn.execute("SELECT name FROM departments")}
    assert departments == {name for name, *_ in config.DEPARTMENT_SEED}
    assert len(rows) == 1                                      # no demo people, only the admin
    admin = rows[0]
    assert (admin["email"], admin["is_admin"], admin["must_change_password"]) == (config.FIRST_ADMIN_EMAIL, 1, 1)
    # the random password is shown once in the console and stored only as a hash
    password = printed.split("temporary password: ")[1].split()[0]
    assert verify_password(password, admin["password_hash"]) and password not in admin["password_hash"]

    db.init_db()                                               # a second start changes nothing
    assert capsys.readouterr().out == ""
    with closing(db.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM staff").fetchone()[0] == 1


def test_first_admin_password_can_come_from_the_env_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "fresh.sqlite3")
    monkeypatch.setattr(config, "DEMO_MODE", False)
    monkeypatch.setattr(config, "FIRST_ADMIN_EMAIL", "head@university.edu")
    monkeypatch.setattr(config, "FIRST_ADMIN_PASSWORD", "A-much-better-password-42")
    db.init_db()
    assert capsys.readouterr().out == ""                       # nothing secret in the console
    with closing(db.connect()) as conn:
        admin = conn.execute("SELECT * FROM staff").fetchone()
    assert admin["email"] == "head@university.edu" and not admin["must_change_password"]
    assert verify_password("A-much-better-password-42", admin["password_hash"])


def test_database_with_shared_department_passwords_is_upgraded(tmp_path, monkeypatch):
    """Before personal accounts every department had one password. Such a database must open,
    keep its requests and lose the old password hashes."""
    old_file = tmp_path / "old.sqlite3"
    with closing(sqlite3.connect(old_file)) as conn:
        conn.executescript(db.SCHEMA)
        conn.executescript("""
            DROP TABLE staff;
            DROP TABLE departments;
            CREATE TABLE departments (
                id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, email TEXT NOT NULL,
                password_hash TEXT NOT NULL, is_admin INTEGER NOT NULL DEFAULT 0);
            INSERT INTO departments (name, email, password_hash) VALUES ('IT', 'old-it@university.edu', 'old-hash');
            INSERT INTO requests (tracking_code, name, student_email, problem, language, category,
                priority, department, workflow, ai_category, ai_priority, ai_confidence, created_at, due_at)
            VALUES ('HD-OLDOL-DOLDO', 'Old Student', 'old@university.edu', 'An old request', 'en', 'IT',
                    'Medium', 'IT', 'standard', 'IT', 'Medium', 0.9, '2026-10-01T08:00:00Z', '2026-10-04T08:00:00Z');
        """)

    monkeypatch.setattr(config, "DB_PATH", old_file)
    monkeypatch.setattr(config, "DEMO_MODE", False)
    monkeypatch.setattr(config, "FIRST_ADMIN_PASSWORD", "A-much-better-password-42")
    db.init_db()
    db.init_db()                                               # starting twice changes nothing
    with closing(db.connect()) as conn:
        assert "password_hash" not in [column["name"] for column in conn.execute("PRAGMA table_info(departments)")]
        assert conn.execute("SELECT COUNT(*) FROM departments").fetchone()[0] == len(config.DEPARTMENT_SEED)
        assert conn.execute("SELECT COUNT(*) FROM staff WHERE is_admin = 1").fetchone()[0] == 1
        row = conn.execute("SELECT * FROM requests").fetchone()
        assert row["name"] == "Old Student" and row["assignee_id"] is None


def test_api_docs_page_is_available_only_in_demo_mode(client, monkeypatch):
    docs = client.get("/api/docs")
    assert docs.status_code == 200 and "swagger" in docs.text.lower()
    assert "content-security-policy" not in docs.headers       # the docs page loads its own scripts
    assert client.get("/api/openapi.json").json()["info"]["title"] == "Helping Desk"
    # a published site does not show how its API is built (audit #18)
    monkeypatch.setattr(config, "DEMO_MODE", False)
    assert client.get("/api/docs").status_code == 404
    assert client.get("/api/openapi.json").status_code == 404


def test_a_site_on_https_tells_browsers_to_stay_on_https(client, monkeypatch):
    assert "strict-transport-security" not in client.get("/").headers      # http://localhost
    monkeypatch.setattr(config, "BASE_URL", "https://helpdesk.sdu.edu.kz")
    assert client.get("/").headers["strict-transport-security"] == "max-age=31536000"
