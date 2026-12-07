"""Personal accounts of the people who work at the desk.

Who is signed in, what an account may do, and how an admin creates, changes
and switches off accounts. Student accounts are in app/students.py.

There are two roles:
  * staff of a department - sees and answers the requests of that department;
  * admin - sees every department and manages the accounts.
"""

import sqlite3

from fastapi import Depends, HTTPException, Request

from app import config, db, routing, services
from app.security import hash_password, new_session_key, temporary_password


# ------------------------------------------------------------------ who is who
def can_sign_in(row: sqlite3.Row) -> bool:
    """A switched-off account never works; a demo account only while DEMO_MODE is on."""
    return bool(row["active"]) and (config.DEMO_MODE or not row["is_demo"])


def as_staff(row: sqlite3.Row) -> dict:
    """The signed-in person, in the shape the rest of the code works with."""
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "department": row["department"],          # None for an admin
        "isAdmin": bool(row["is_admin"]),
        "mustChangePassword": bool(row["must_change_password"]),
    }


def account_view(row: sqlite3.Row) -> dict:
    """An account as an admin sees it. Password hashes never leave the server."""
    return {
        **as_staff(row),
        "departmentLabel": routing.label(row["department"]) if row["department"] else None,
        "active": bool(row["active"]),
        "canSignIn": can_sign_in(row),
        "isDemo": bool(row["is_demo"]),
        "createdAt": row["created_at"],
        "lastLoginAt": row["last_login_at"],
    }


# ------------------------------------------------------------------- sign-in
def sign_in(request: Request, conn: sqlite3.Connection, row: sqlite3.Row) -> None:
    """Remember the person in the signed cookie of the browser (a student signed in
    in the same browser stays signed in: the two are kept apart)."""
    request.session["staff"] = {"id": row["id"], "key": row["session_key"]}
    conn.execute("UPDATE staff SET last_login_at = ? WHERE id = ?", (db.to_iso(db.utcnow()), row["id"]))
    conn.commit()


def current_staff(request: Request, conn: sqlite3.Connection = Depends(db.get_db)) -> dict | None:
    """The signed-in person or None.

    The account is read from the database on every request, so a switched-off account,
    a new role or a changed password takes effect at once, not after the next login.
    """
    session = request.session.get("staff") or {}
    row = get(conn, session.get("id"))
    if row is None or row["session_key"] != session.get("key") or not can_sign_in(row):
        request.session.pop("staff", None)
        return None
    return as_staff(row)


def signed_in(staff: dict | None = Depends(current_staff)) -> dict:
    """Any signed-in account, also one that still has a temporary password."""
    if staff is None:
        raise HTTPException(status_code=401, detail="Please sign in.")
    return staff


def require_staff(staff: dict = Depends(signed_in)) -> dict:
    """A signed-in account that may work: a temporary password has to be replaced first."""
    if staff["mustChangePassword"]:
        raise HTTPException(status_code=403, detail="Please choose your own password first.")
    return staff


def require_admin(staff: dict = Depends(require_staff)) -> dict:
    if not staff["isAdmin"]:
        raise HTTPException(status_code=403, detail="Only an admin can do this.")
    return staff


# ------------------------------------------------------------------- lookups
def get(conn: sqlite3.Connection, staff_id: int | None) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM staff WHERE id = ?", (staff_id,)).fetchone()


def find_by_email(conn: sqlite3.Connection, email: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM staff WHERE email = ?", (email.strip().lower(),)).fetchone()


def list_all(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM staff ORDER BY active DESC, is_admin DESC, department, name").fetchall()


def team(conn: sqlite3.Connection, department: str | None = None) -> list[sqlite3.Row]:
    """The people who can own a request: of one department, or everybody when it is None."""
    if department is None:
        rows = conn.execute("SELECT * FROM staff ORDER BY name").fetchall()
    else:
        rows = conn.execute("SELECT * FROM staff WHERE department = ? ORDER BY name", (department,)).fetchall()
    return [row for row in rows if can_sign_in(row)]


# ------------------------------------------------------------------- changes
def create(conn: sqlite3.Connection, *, name: str, email: str, department: str | None,
           is_admin: bool) -> tuple[sqlite3.Row, str]:
    """A new account with a temporary password. The password is returned once, to show it to the admin."""
    if find_by_email(conn, email):
        raise ValueError("An account with this email already exists.")
    if not is_admin and department is None:
        raise ValueError("Choose the department of the person.")
    password = temporary_password()
    staff_id = db.add_staff(conn, name, email, None if is_admin else department, password, temporary=True)
    conn.commit()
    return get(conn, staff_id), password


def set_password(conn: sqlite3.Connection, staff_id: int, password: str, *, temporary: bool) -> str:
    """Store a new password and return the new session key.

    The session key changes, so every browser that was signed in to the account is signed out,
    and links for a forgotten password that were sent earlier stop working.
    A demo account stops being one: its password is no longer the well-known demo password.
    """
    key = new_session_key()
    conn.execute(
        "UPDATE staff SET password_hash = ?, must_change_password = ?, session_key = ?, is_demo = 0 WHERE id = ?",
        (hash_password(password), int(temporary), key, staff_id))
    conn.execute("DELETE FROM password_resets WHERE account = 'staff' AND account_id = ?", (staff_id,))
    conn.commit()
    return key


def reset_password(conn: sqlite3.Connection, row: sqlite3.Row) -> str:
    """A new temporary password, for somebody who forgot theirs. The admin passes it on."""
    password = temporary_password()
    set_password(conn, row["id"], password, temporary=True)
    return password


def update(conn: sqlite3.Connection, row: sqlite3.Row, admin: dict, *, name: str | None = None,
           department: str | None = None, is_admin: bool | None = None,
           active: bool | None = None) -> sqlite3.Row:
    """Change an account; None leaves a value as it is.

    Raises ValueError with a readable message when the change is not allowed.
    """
    new_admin = bool(row["is_admin"]) if is_admin is None else is_admin
    new_active = bool(row["active"]) if active is None else active
    new_department = None if new_admin else (department or row["department"])
    if not new_admin and new_department is None:
        raise ValueError("Choose the department of the person.")

    # An admin can not remove their own rights, so there is always at least one admin left:
    # the one who is making the change.
    if row["id"] == admin["id"] and (not new_admin or not new_active):
        raise ValueError("You can not switch off your own account or give up your own admin rights.")

    conn.execute("UPDATE staff SET name = ?, department = ?, is_admin = ?, active = ? WHERE id = ?",
                 (name or row["name"], new_department, int(new_admin), int(new_active), row["id"]))

    # Requests must not hang on a person who can no longer answer them.
    if not new_active:
        conn.execute("DELETE FROM password_resets WHERE account = 'staff' AND account_id = ?", (row["id"],))
        services.release_requests(conn, row["id"], admin["name"],
                                  f"the account of {row['name']} was switched off")
    elif not new_admin and (row["is_admin"] or new_department != row["department"]):
        services.release_requests(conn, row["id"], admin["name"],
                                  f"{row['name']} now works in another department",
                                  keep_department=new_department)
    conn.commit()
    return get(conn, row["id"])
