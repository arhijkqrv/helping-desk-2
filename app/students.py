"""Student accounts.

A student signs in with the university email and a password. Every request belongs
to the student who sent it, and only that student can open it, answer the desk, rate
the answer or reopen it. Requests sent before student accounts existed have no owner:
their tracking code alone still opens them.

A student and a desk account can be signed in in the same browser at the same time:
they are kept apart in the cookie ("student" and "staff").

A forgotten password is replaced through a link by email (app/passwords.py), or an admin
gives a temporary one (the Students page); a temporary password has to be replaced first.
"""

import sqlite3

from fastapi import Depends, HTTPException, Request

from app import config, db, routing, services
from app.security import hash_password, new_session_key, temporary_password


# ------------------------------------------------------------------ who is who
def can_sign_in(row: sqlite3.Row) -> bool:
    """A switched-off account never works; a demo student only while DEMO_MODE is on."""
    return bool(row["active"]) and (config.DEMO_MODE or not row["is_demo"])


def as_student(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "name": row["name"], "email": row["email"],
            "mustChangePassword": bool(row["must_change_password"])}


def student_view(row: sqlite3.Row) -> dict:
    """A student account as an admin sees it. Password hashes never leave the server."""
    return {
        **as_student(row),
        "active": bool(row["active"]),
        "canSignIn": can_sign_in(row),
        "isDemo": bool(row["is_demo"]),
        "emailConfirmed": row["email_confirmed_at"] is not None,      # app/confirmations.py
        "createdAt": row["created_at"],
        "lastLoginAt": row["last_login_at"],
        "requests": row["requests"],
    }


def get(conn: sqlite3.Connection, student_id: int | None) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()


def find_by_email(conn: sqlite3.Connection, email: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM students WHERE email = ?", (email.strip().lower(),)).fetchone()


# ------------------------------------------------------------------- sign-in
def sign_in(request: Request, conn: sqlite3.Connection, row: sqlite3.Row) -> None:
    """Remember the student in the signed cookie of the browser."""
    request.session["student"] = {"id": row["id"], "key": row["session_key"]}
    conn.execute("UPDATE students SET last_login_at = ? WHERE id = ?", (db.to_iso(db.utcnow()), row["id"]))
    conn.commit()


def current_student(request: Request, conn: sqlite3.Connection = Depends(db.get_db)) -> dict | None:
    """The signed-in student or None. Read from the database on every request."""
    session = request.session.get("student") or {}
    row = get(conn, session.get("id"))
    if row is None or row["session_key"] != session.get("key") or not can_sign_in(row):
        request.session.pop("student", None)
        return None
    return as_student(row)


def signed_in_student(student: dict | None = Depends(current_student)) -> dict:
    """Any signed-in student, also one who still has a temporary password."""
    if student is None:
        raise HTTPException(status_code=401, detail="Please sign in to continue.")
    return student


def require_student(student: dict = Depends(signed_in_student)) -> dict:
    """A student who may use the desk: a temporary password has to be replaced first."""
    if student["mustChangePassword"]:
        raise HTTPException(status_code=403, detail="Please choose your own password first.")
    return student


# ------------------------------------------------------------------- changes
def register(conn: sqlite3.Connection, *, name: str, email: str, password: str,
             confirmed: bool = True) -> sqlite3.Row:
    """A new account. Raises ValueError when the email already has one.
    confirmed=False: the account waits for the link from the letter (app/confirmations.py)."""
    if find_by_email(conn, email):
        raise ValueError("An account with this email already exists. Please sign in.")
    student_id = db.add_student(conn, name, email, password, confirmed=confirmed)
    conn.commit()
    return get(conn, student_id)


def set_password(conn: sqlite3.Connection, student_id: int, password: str, *, temporary: bool = False) -> str:
    """Store a new password and return the new session key.

    The session key changes, so every browser that was signed in to the account is signed out,
    and links for a forgotten password that were sent earlier stop working.
    A demo student stops being one: the password is no longer the well-known demo password.
    """
    key = new_session_key()
    conn.execute(
        "UPDATE students SET password_hash = ?, must_change_password = ?, session_key = ?, is_demo = 0 WHERE id = ?",
        (hash_password(password), int(temporary), key, student_id))
    conn.execute("DELETE FROM password_resets WHERE account = 'student' AND account_id = ?", (student_id,))
    conn.commit()
    return key


def reset_password(conn: sqlite3.Connection, row: sqlite3.Row) -> str:
    """A temporary password made by an admin. The student replaces it at the next sign-in."""
    password = temporary_password()
    set_password(conn, row["id"], password, temporary=True)
    return password


def set_active(conn: sqlite3.Connection, row: sqlite3.Row, active: bool) -> sqlite3.Row:
    """Switch an account off or on. A switched-off student is signed out at once (see
    current_student); the requests stay, and the desk can still answer them."""
    conn.execute("UPDATE students SET active = ? WHERE id = ?", (int(active), row["id"]))
    if not active:
        conn.execute("DELETE FROM password_resets WHERE account = 'student' AND account_id = ?", (row["id"],))
    conn.commit()
    return get(conn, row["id"])


def list_all(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Every student account with the number of its requests: switched-off ones last."""
    return conn.execute(
        """SELECT students.*, COUNT(requests.id) AS requests FROM students
           LEFT JOIN requests ON requests.student_id = students.id
           GROUP BY students.id ORDER BY students.active DESC, students.name""").fetchall()


def get_with_requests(conn: sqlite3.Connection, student_id: int) -> sqlite3.Row | None:
    return conn.execute(
        """SELECT students.*, COUNT(requests.id) AS requests FROM students
           LEFT JOIN requests ON requests.student_id = students.id
           WHERE students.id = ? GROUP BY students.id""", (student_id,)).fetchone()


# ------------------------------------------------------------------ requests
def request_list(conn: sqlite3.Connection, student_id: int) -> list[dict]:
    """The requests of one student, newest first: what the "My requests" page shows."""
    rows = conn.execute("SELECT * FROM requests WHERE student_id = ? ORDER BY id DESC", (student_id,)).fetchall()
    unread = unread_requests(conn, student_id)
    return [{
        "trackingCode": row["tracking_code"],          # the request ID the student sees
        "subject": services.title_of(row),
        "status": row["status"],
        "departmentLabel": routing.label(row["department"]),
        "createdAt": row["created_at"],
        "waitingForStudent": row["status"] == config.WAITING,
        "unclear": bool(row["unclear"]),              # the desk asked the student to describe the problem
        "unread": row["id"] in unread,                # the department answered since the student last looked
    } for row in rows]


def unread_requests(conn: sqlite3.Connection, student_id: int) -> set[int]:
    """Requests with an answer of the department that came after the student last opened them.
    Messages are compared by their number, which always grows, not by time. Internal notes of
    staff do not count: the student never sees them."""
    return {row["id"] for row in conn.execute(
        """SELECT DISTINCT requests.id FROM requests
           JOIN messages ON messages.request_id = requests.id
           WHERE requests.student_id = ? AND messages.author = 'staff' AND messages.internal = 0
             AND messages.id > requests.student_seen_message""", (student_id,))}


def mark_seen(conn: sqlite3.Connection, request_id: int) -> None:
    """The student opened the request: its answers are not new any more. Nothing is written when
    nothing new came: an open page asks for news every few seconds (public/common.js keepFresh)."""
    seen, latest = conn.execute(
        """SELECT student_seen_message, (SELECT COALESCE(MAX(id), 0) FROM messages WHERE request_id = ?)
           FROM requests WHERE id = ?""", (request_id, request_id)).fetchone()
    if seen is not None and seen >= latest:
        return
    conn.execute("UPDATE requests SET student_seen_message = ? WHERE id = ?", (latest, request_id))
    conn.commit()
