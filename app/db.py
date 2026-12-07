"""SQLite database: connection, tables, departments and the first accounts.

The database is the file data/helpdesk.sqlite3, or Turso in the cloud when TURSO_DATABASE_URL
is set (app/turso.py): on Vercel a file does not last. Both understand the same SQL."""

import os
import shutil
import sqlite3
import tempfile
import time
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import config, turso
from app.security import hash_password, new_session_key, temporary_password

SCHEMA = """
-- Units of the university. The email is the shared mailbox for notifications.
CREATE TABLE IF NOT EXISTS departments (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name     TEXT NOT NULL UNIQUE,
    email    TEXT NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0     -- 1 = the mailbox of the help desk administration
);

-- Students. A student signs in with the university email; every request belongs to one.
CREATE TABLE IF NOT EXISTS students (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT NOT NULL UNIQUE,          -- the login, stored in lower case
    name          TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    session_key   TEXT NOT NULL,                 -- changes with the password: older sign-ins stop working
    consent_at    TEXT NOT NULL,                 -- agreed to the processing of personal data
    is_demo       INTEGER NOT NULL DEFAULT 0,    -- demo accounts work only while DEMO_MODE is on
    created_at    TEXT NOT NULL,
    last_login_at TEXT
);

-- People who work at the desk. Everybody signs in with a personal account.
CREATE TABLE IF NOT EXISTS staff (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    email                TEXT NOT NULL UNIQUE,          -- the login, stored in lower case
    name                 TEXT NOT NULL,
    department           TEXT,                          -- NULL for an admin, who sees every department
    is_admin             INTEGER NOT NULL DEFAULT 0,
    password_hash        TEXT NOT NULL,
    must_change_password INTEGER NOT NULL DEFAULT 0,    -- 1 while the password is a temporary one
    session_key          TEXT NOT NULL,                 -- changes with the password: older sign-ins stop working
    active               INTEGER NOT NULL DEFAULT 1,    -- accounts are switched off, never deleted
    is_demo              INTEGER NOT NULL DEFAULT 0,    -- demo accounts work only while DEMO_MODE is on
    created_at           TEXT NOT NULL,
    last_login_at        TEXT
);

-- One-time links for a forgotten password (app/passwords.py). Only a hash of the secret
-- in the link is stored: the database alone never lets anybody set a password.
CREATE TABLE IF NOT EXISTS password_resets (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    account    TEXT NOT NULL,                  -- 'student' or 'staff'
    account_id INTEGER NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

-- One-time links that confirm the email of a new student account (app/confirmations.py).
-- Every registration keeps its own name and password: the link that is opened decides them.
CREATE TABLE IF NOT EXISTS email_confirmations (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id    INTEGER NOT NULL REFERENCES students (id) ON DELETE CASCADE,
    token_hash    TEXT NOT NULL UNIQUE,
    name          TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    expires_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS requests (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    tracking_code   TEXT NOT NULL UNIQUE,
    name            TEXT NOT NULL,
    student_email   TEXT NOT NULL,
    problem         TEXT NOT NULL,
    language        TEXT NOT NULL,

    -- current values (staff can correct them)
    category        TEXT NOT NULL,
    priority        TEXT NOT NULL,
    department      TEXT NOT NULL,
    workflow        TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'New',
    needs_review    INTEGER NOT NULL DEFAULT 0,

    -- what the AI decided at the start (never changed, used for analytics)
    ai_category     TEXT NOT NULL,
    ai_priority     TEXT NOT NULL,
    ai_confidence   REAL NOT NULL,
    ai_needs_review INTEGER NOT NULL DEFAULT 0,
    ai_source       TEXT NOT NULL DEFAULT 'model',
    ai_signals      TEXT NOT NULL DEFAULT '[]',
    ai_keywords     TEXT NOT NULL DEFAULT '[]',
    ai_summary      TEXT,

    is_demo         INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    due_at          TEXT NOT NULL,
    started_at      TEXT,
    resolved_at     TEXT,
    escalated_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_requests_department ON requests (department, status);
CREATE INDEX IF NOT EXISTS idx_requests_created ON requests (created_at);

-- History of everything that happened to a request (the tracking timeline).
CREATE TABLE IF NOT EXISTS request_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id INTEGER NOT NULL REFERENCES requests (id) ON DELETE CASCADE,
    kind       TEXT NOT NULL,
    actor      TEXT NOT NULL,
    message    TEXT NOT NULL,
    public     INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_request ON request_events (request_id, id);

-- Every email the system sent or would have sent (when SMTP is not configured).
CREATE TABLE IF NOT EXISTS notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id INTEGER REFERENCES requests (id) ON DELETE CASCADE,
    recipient  TEXT NOT NULL,
    subject    TEXT NOT NULL,
    body       TEXT NOT NULL,
    status     TEXT NOT NULL,
    error      TEXT,
    created_at TEXT NOT NULL
);

-- The conversation inside a request: answers of staff, answers of the student
-- and internal notes that only staff can see.
CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id  INTEGER NOT NULL REFERENCES requests (id) ON DELETE CASCADE,
    author      TEXT NOT NULL,              -- 'student' or 'staff'
    author_name TEXT NOT NULL,              -- student's name or the department account
    body        TEXT NOT NULL,
    internal    INTEGER NOT NULL DEFAULT 0, -- 1 = note for staff only
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_request ON messages (request_id, id);

-- Routing rules: which department gets which category. An admin changes them on the
-- Routing page; the defaults come from app/config.py.
CREATE TABLE IF NOT EXISTS routing_rules (
    category   TEXT PRIMARY KEY,
    department TEXT NOT NULL,
    updated_by TEXT,
    updated_at TEXT
);

-- Single values an admin can change: the manual-review department and threshold.
CREATE TABLE IF NOT EXISTS settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_by TEXT,
    updated_at TEXT
);

-- Answers to frequent questions. Shown on the FAQ page, suggested under the request
-- form and offered to staff as ready answers.
CREATE TABLE IF NOT EXISTS faq_articles (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    category    TEXT NOT NULL,              -- decides which department looks after the answer
    language    TEXT NOT NULL,
    question    TEXT NOT NULL,
    answer      TEXT NOT NULL,
    published   INTEGER NOT NULL DEFAULT 1,
    is_demo     INTEGER NOT NULL DEFAULT 0,
    views       INTEGER NOT NULL DEFAULT 0,
    helpful_yes INTEGER NOT NULL DEFAULT 0,
    helpful_no  INTEGER NOT NULL DEFAULT 0,
    created_by  TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    -- a machine translation (app/translate.py) points to the answer it was made from
    translated_from INTEGER REFERENCES faq_articles (id) ON DELETE SET NULL
);

-- One row every time a student found the answer under the request form
-- and therefore did not have to send a request.
CREATE TABLE IF NOT EXISTS faq_deflections (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    article_id INTEGER REFERENCES faq_articles (id) ON DELETE SET NULL,
    category   TEXT NOT NULL,
    language   TEXT NOT NULL,
    is_demo    INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

-- Ready answers. department NULL = available to every department.
CREATE TABLE IF NOT EXISTS reply_templates (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    department TEXT,
    language   TEXT NOT NULL,
    title      TEXT NOT NULL,
    body       TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- The files of conversations when the database is Turso (app/attachments.py): the disk of
-- Vercel does not keep them. With the database in a file they lie in data/attachments instead.
CREATE TABLE IF NOT EXISTS file_parts (
    stored TEXT NOT NULL,           -- the random name kept in messages.file_stored
    part   INTEGER NOT NULL,        -- pieces of 512 KB, from 0
    data   BLOB NOT NULL,
    PRIMARY KEY (stored, part)
);
"""

# Columns added after the first version. A database created earlier gets them
# on the next start, so nobody has to delete their data to upgrade.
ADDED_REQUEST_COLUMNS = {
    "first_reply_at": "TEXT",                       # first answer of staff to the student
    "waiting_since": "TEXT",                        # set while the status is "Waiting for student"
    "paused_seconds": "INTEGER NOT NULL DEFAULT 0",  # time the deadline clock was stopped
    "reminded_at": "TEXT",                          # reminder sent while waiting for the student
    "rating": "INTEGER",                            # student's rating of the answer, 1..5
    "rating_comment": "TEXT",
    "rated_at": "TEXT",
    "reopened_count": "INTEGER NOT NULL DEFAULT 0",
    "consent_at": "TEXT",                           # when the student agreed to data processing
    "anonymised_at": "TEXT",                        # personal data removed after the retention period
    "assignee_id": "INTEGER REFERENCES staff (id)",  # the person who owns the request (NULL = nobody yet)
    "student_id": "INTEGER REFERENCES students (id)",  # the student who sent it (NULL = sent without an account)
    "subject": "TEXT",                              # the subject line the student wrote
    "details": "TEXT",                              # optional supporting information
    "unclear": "INTEGER NOT NULL DEFAULT 0",        # 1 = the description does not look like real words
    "clarification": "TEXT",                        # the student's explanation of an unclear request
    "ui_language": "TEXT",                          # language of the page the request was sent from (en/ru/kk)
    "student_seen_message": "INTEGER",              # the last message the student has seen: later answers are new
    "example": "TEXT",                              # a step-by-step example (app/examples.py), NULL = a usual request
}
# A message can carry a file (app/attachments.py); the file itself lives in data/attachments.
ADDED_MESSAGE_COLUMNS = {
    "file_name": "TEXT",            # the name people see, e.g. "Скриншот 1.png"
    "file_type": "TEXT",            # image/png, image/jpeg or application/pdf
    "file_size": "INTEGER",         # bytes
    "file_stored": "TEXT",          # the random name on the disk, never shown to people
}

ADDED_STUDENT_COLUMNS = {
    "active": "INTEGER NOT NULL DEFAULT 1",          # an admin can switch an account off
    "must_change_password": "INTEGER NOT NULL DEFAULT 0",  # 1 while the password is a temporary one
}


# ----------------------------------------------------------------------- time
def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def to_iso(moment: datetime) -> str:
    """All timestamps are stored in UTC as 2026-10-05T09:30:00Z."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def from_iso(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


# ----------------------------------------------------------------- connection
# While the demo data are written (working_copy below), connect() opens a local copy.
_working_copy: Path | None = None
# Tables a working copy leaves out: the files are big and the demo data do not touch them.
NOT_COPIED = ("file_parts",)


def on_turso() -> bool:
    return bool(config.TURSO_DATABASE_URL) and _working_copy is None


def connect() -> sqlite3.Connection:
    if _working_copy is not None:
        return open_file(_working_copy)
    if config.TURSO_DATABASE_URL:
        return turso.Connection(config.TURSO_DATABASE_URL, config.TURSO_AUTH_TOKEN)
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    return open_file(config.DB_PATH)


def open_file(path: Path) -> sqlite3.Connection:
    # check_same_thread=False: FastAPI may open and use the connection in different
    # worker threads, but one connection always serves only one request.
    conn = sqlite3.connect(path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def working_copy():
    """With Turso: while the block runs, connect() opens a copy of the Turso database in a local
    file, and at the end the changes made in the copy go to Turso in one transaction.
    scripts/seed_demo.py writes thousands of rows: one by one over the internet they would take
    minutes, and Turso gives a transaction only about 5 seconds."""
    global _working_copy
    if not on_turso():          # a file already, or a copy is open: nothing to do
        yield
        return
    folder = Path(tempfile.mkdtemp(prefix="helpdesk-copy-"))
    remote = turso.Connection(config.TURSO_DATABASE_URL, config.TURSO_AUTH_TOKEN)
    try:
        with closing(sqlite3.connect(folder / "copy.sqlite3")) as local:
            local.row_factory = sqlite3.Row
            turso.copy_into(remote, local, skip=NOT_COPIED)
            before = turso.snapshot(local, skip=NOT_COPIED)
        _working_copy = folder / "copy.sqlite3"
        yield
        _working_copy = None
        with closing(open_file(folder / "copy.sqlite3")) as local:
            turso.apply(remote, turso.changes(before, local, skip=NOT_COPIED))
    finally:
        _working_copy = None
        remote.close()
        shutil.rmtree(folder, ignore_errors=True)


def get_db():
    """FastAPI dependency: one connection per HTTP request."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def in_memory() -> sqlite3.Connection:
    """An empty database with the same tables that lives only in the memory of the computer and
    is gone when it is closed. The system check works in it (app/system_check.py), so it can
    not touch the requests of the site."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    create_tables(conn)
    seed_departments(conn)
    conn.commit()
    return conn


# ----------------------------------------------------------------------- setup
def create_tables(conn: sqlite3.Connection) -> None:
    """Every table; a database of an older version also gets the columns it does not have yet."""
    conn.executescript(SCHEMA)
    add_missing_columns(conn, "requests", ADDED_REQUEST_COLUMNS)
    mark_old_answers_read(conn)
    add_missing_columns(conn, "students", ADDED_STUDENT_COLUMNS)
    add_email_confirmation(conn)
    add_missing_columns(conn, "messages", ADDED_MESSAGE_COLUMNS)
    add_missing_columns(conn, "departments", {"label": "TEXT"})   # NULL = the default name
    add_missing_columns(conn, "faq_articles",
                        {"translated_from": "INTEGER REFERENCES faq_articles (id) ON DELETE SET NULL"})


def init_db() -> None:
    """Tables and the first rows. Every step is saved on its own: Turso gives a transaction only
    about 5 seconds."""
    with start_lock():
        prepare()


START_LOCK_SECONDS = 30


@contextmanager
def start_lock():
    """On Turso Vercel may start two copies of the server at the same moment. One prepares the
    database while the other waits, then finds everything ready: the columns, the accounts and
    the ready answers are made once. A lock older than START_LOCK_SECONDS belongs to a copy
    that stopped, and is taken over."""
    if not on_turso():
        yield
        return
    with closing(connect()) as conn:
        conn.executescript("CREATE TABLE IF NOT EXISTS start_lock "
                           "(id INTEGER PRIMARY KEY CHECK (id = 1), until TEXT NOT NULL)")
        give_up = time.monotonic() + START_LOCK_SECONDS
        while True:
            now = utcnow()
            taken = conn.execute(
                """INSERT INTO start_lock (id, until) VALUES (1, ?)
                   ON CONFLICT (id) DO UPDATE SET until = excluded.until WHERE start_lock.until < ?""",
                (to_iso(now + timedelta(seconds=START_LOCK_SECONDS)), to_iso(now))).rowcount == 1
            conn.commit()
            if taken or time.monotonic() > give_up:
                break
            time.sleep(0.5)
        try:
            yield
        finally:
            conn.execute("DELETE FROM start_lock")
            conn.commit()


def prepare() -> None:
    with closing(connect()) as conn:
        if not on_turso():
            conn.execute("PRAGMA journal_mode = WAL")
        create_tables(conn)
        conn.commit()
        remove_shared_passwords(conn)
        seed_departments(conn)
        seed_routing(conn)
        conn.commit()
        seed_staff(conn)
        seed_students(conn)
        seed_templates(conn)
        name_the_button_in_templates(conn)
        conn.commit()


def add_missing_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    """A tiny migration: add the columns that an older database does not have yet."""
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    for name, definition in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def add_email_confirmation(conn: sqlite3.Connection) -> None:
    """The column for a confirmed email (app/confirmations.py). Accounts that existed before
    it count as confirmed: their owners already use them. This runs once, when the column is new."""
    if "email_confirmed_at" not in {row["name"] for row in conn.execute("PRAGMA table_info(students)")}:
        conn.execute("ALTER TABLE students ADD COLUMN email_confirmed_at TEXT")
        conn.execute("UPDATE students SET email_confirmed_at = created_at")


def mark_old_answers_read(conn: sqlite3.Connection) -> None:
    """Requests from before the "new answer" marks (and demo requests written straight into the
    database) count as read: the student has seen every message they have so far."""
    conn.execute("""UPDATE requests SET student_seen_message =
                        (SELECT COALESCE(MAX(id), 0) FROM messages WHERE messages.request_id = requests.id)
                    WHERE student_seen_message IS NULL""")


def seed_templates(conn: sqlite3.Connection) -> None:
    """Put the ready answers into an empty table (only on the first start)."""
    if conn.execute("SELECT 1 FROM reply_templates LIMIT 1").fetchone():
        return
    now = to_iso(utcnow())
    conn.executemany(
        "INSERT INTO reply_templates (department, language, title, body, created_at) VALUES (NULL, ?, ?, ?, ?)",
        [(language, title, body, now) for language, title, body in config.TEMPLATE_SEED])


# The first ready answers named the button "The problem is not solved" in English in every
# language. Since the pages speak Russian and Kazakh, the button has a name in each of them.
BUTTON_NAMES = {"ru": "«Проблема не решена»", "kk": "«Мәселе шешілмеді»"}


def name_the_button_in_templates(conn: sqlite3.Connection) -> None:
    for language, name in BUTTON_NAMES.items():
        conn.execute("UPDATE reply_templates SET body = REPLACE(body, '«The problem is not solved»', ?) "
                     "WHERE language = ?", (name, language))


def remove_shared_passwords(conn: sqlite3.Connection) -> None:
    """Before personal accounts every department had one shared password.
    A database of that version still holds the old hashes: remove them."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(departments)")}
    if "password_hash" not in columns:
        return
    if sqlite3.sqlite_version_info >= (3, 35):
        conn.execute("ALTER TABLE departments DROP COLUMN password_hash")
    else:   # an old SQLite can not drop a column: at least erase the hashes
        conn.execute("UPDATE departments SET password_hash = ''")


def seed_departments(conn: sqlite3.Connection) -> None:
    """Create the departments and keep their mailboxes in sync with .env."""
    for name, email_env, default_email in config.DEPARTMENT_SEED:
        email = (os.getenv(email_env) or default_email).strip()
        row = conn.execute("SELECT * FROM departments WHERE name = ?", (name,)).fetchone()
        if row is None:
            conn.execute("INSERT INTO departments (name, email, is_admin) VALUES (?, ?, ?)",
                         (name, email, int(name == config.ADMIN_NAME)))
        elif row["email"] != email:
            conn.execute("UPDATE departments SET email = ? WHERE id = ?", (email, row["id"]))


def add_staff(conn: sqlite3.Connection, name: str, email: str, department: str | None, password: str, *,
              temporary: bool = False, is_demo: bool = False) -> int:
    """Store a new account. department None = an admin. Returns the id of the account."""
    cursor = conn.execute(
        """INSERT INTO staff (email, name, department, is_admin, password_hash, must_change_password,
                              session_key, is_demo, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (email.lower(), name, department, int(department is None), hash_password(password),
         int(temporary), new_session_key(), int(is_demo), to_iso(utcnow())))
    return cursor.lastrowid


def seed_staff(conn: sqlite3.Connection, restore: bool = False) -> None:
    """The accounts a fresh site starts with.

    Demo mode: the demo people of app/config.py. With restore=True the ones that were
    changed during a demo (new password, switched off, renamed) get their demo state back.
    Otherwise: one admin, who then creates the accounts of everybody else.
    """
    if config.DEMO_MODE:
        for name, email, department, password in config.DEMO_STAFF:
            row = conn.execute("SELECT * FROM staff WHERE email = ?", (email,)).fetchone()
            if row is None:
                add_staff(conn, name, email, department, password, is_demo=True)
                conn.commit()                   # one account at a time: hashing a password takes a while
            elif restore and not (row["is_demo"] and row["active"] and row["name"] == name
                                  and row["department"] == department):
                conn.execute(
                    """UPDATE staff SET name = ?, department = ?, is_admin = ?, password_hash = ?,
                           must_change_password = 0, session_key = ?, active = 1, is_demo = 1 WHERE id = ?""",
                    (name, department, int(department is None), hash_password(password),
                     new_session_key(), row["id"]))
        return

    if conn.execute("SELECT 1 FROM staff WHERE is_admin = 1 AND active = 1 AND is_demo = 0").fetchone():
        return
    if conn.execute("SELECT 1 FROM staff WHERE email = ?", (config.FIRST_ADMIN_EMAIL,)).fetchone():
        print(f"[accounts] WARNING: no active admin, and {config.FIRST_ADMIN_EMAIL} already exists. "
              "Set another FIRST_ADMIN_EMAIL in .env to get a new admin account.")
        return
    password = config.FIRST_ADMIN_PASSWORD or temporary_password()
    add_staff(conn, "Help desk admin", config.FIRST_ADMIN_EMAIL, None, password,
              temporary=not config.FIRST_ADMIN_PASSWORD)
    if not config.FIRST_ADMIN_PASSWORD:
        print(f"[accounts] Created the admin {config.FIRST_ADMIN_EMAIL} with the temporary password: "
              f"{password}  (shown once: sign in and choose your own)")


def add_student(conn: sqlite3.Connection, name: str, email: str, password: str, *, is_demo: bool = False,
                confirmed: bool = True) -> int:
    """Store a new student account. Creating it means agreeing to the data processing.
    confirmed=False: it waits for the link from the confirmation letter (app/confirmations.py)."""
    now = to_iso(utcnow())
    cursor = conn.execute(
        """INSERT INTO students (email, name, password_hash, session_key, consent_at, is_demo, created_at,
                                 email_confirmed_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (email.lower(), name, hash_password(password), new_session_key(), now, int(is_demo), now,
         now if confirmed else None))
    return cursor.lastrowid


def seed_students(conn: sqlite3.Connection, restore: bool = False) -> None:
    """Demo mode: the demo students of app/config.py. With restore=True a demo student whose
    password or name was changed during a demo gets the demo state back."""
    if not config.DEMO_MODE:
        return
    for name, email, password in config.DEMO_STUDENTS:
        row = conn.execute("SELECT * FROM students WHERE email = ?", (email,)).fetchone()
        if row is None:
            add_student(conn, name, email, password, is_demo=True)
            conn.commit()
        elif restore and not (row["is_demo"] and row["name"] == name and row["active"]
                              and not row["must_change_password"]):
            conn.execute("""UPDATE students SET name = ?, password_hash = ?, session_key = ?, is_demo = 1,
                                active = 1, must_change_password = 0 WHERE id = ?""",
                         (name, hash_password(password), new_session_key(), row["id"]))


def seed_routing(conn: sqlite3.Connection) -> None:
    """The default routing rules of app/config.py, for every category that has no rule yet."""
    for category, department in config.CATEGORY_TO_DEPARTMENT.items():
        conn.execute("INSERT OR IGNORE INTO routing_rules (category, department) VALUES (?, ?)",
                     (category, department))
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('triage_department', ?)",
                 (config.TRIAGE_DEPARTMENT,))
