"""Confirming the email of a new student account (task 3.2 of the audit).

1. A student registers: the account is made, but it can not sign in yet.
2. A one-time link goes to the address (the same way as a link for a forgotten password,
   app/passwords.py): only a hash of its secret is stored, and the log of emails keeps the
   letter without the link.
3. The link works for CONFIRMATION_HOURS. Opening it confirms the address and signs in.
4. "Register" answers the same whether the email was free or already had an account
   (audit issue #36), so nobody can find out by trying who has an account. The owner of an
   account that is already confirmed gets a letter instead: somebody tried to register.

Every registration keeps its own name and password with its own link, and the link that is
opened decides them. So somebody who registers with another person's address first can not
choose that person's password: the owner opens the link of the own registration.

Accounts from before this check, demo students and accounts made with Google (Google has
checked the address) count as confirmed. The check is on while email is set up, and in
DEMO_MODE, where the link is shown on the page instead (like in app/passwords.py). A site
without email and without DEMO_MODE could not send a link: there a new account works at once.
"""

import hashlib
import secrets
import sqlite3
from datetime import timedelta

from app import config, db, emailer, i18n, passwords, students
from app.security import hash_password, new_session_key

DEAD_LINK = "This link does not work any more. Sign in to ask for a new one."


def required() -> bool:
    return config.EMAIL_ENABLED or config.DEMO_MODE


def confirmed(row: sqlite3.Row) -> bool:
    return row["email_confirmed_at"] is not None


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def send_link(conn: sqlite3.Connection, row: sqlite3.Row, language: str, *, name: str | None = None,
              password_hash: str | None = None) -> str | None:
    """A new link for an account that is not confirmed yet, with the name and password of the
    registration it belongs to (the account's own when they are not given).
    Returns the link only when it is shown on the page (a demo without email)."""
    token = secrets.token_urlsafe(32)
    now = db.utcnow()
    conn.execute(
        """INSERT INTO email_confirmations (student_id, token_hash, name, password_hash, created_at, expires_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (row["id"], _hash(token), name or row["name"], password_hash or row["password_hash"], db.to_iso(now),
         db.to_iso(now + timedelta(hours=config.CONFIRMATION_HOURS))))
    conn.commit()

    # the secret is in the part after "#": browsers never send that part to a server
    link = f"{config.BASE_URL}/confirm-email.html#token={token}"

    def letter(address: str) -> str:
        text = i18n.tr(language, "Please confirm that this address is yours: open this link within {hours} hours, "
                                 "and your Helping Desk account starts working:\n{link}\n\n"
                                 "If you did not register, do nothing: without the link the account does not work.",
                       hours=config.CONFIRMATION_HOURS, link=address)
        return i18n.tr(language, "Hello {name},\n\n{text}\n\nHelping Desk\n", name=name or row["name"], text=text)

    emailer.send(conn, None, row["email"], i18n.tr(language, "[Helping Desk] Confirm your email"),
                 letter(link), log_body=letter(i18n.tr(language, passwords.NO_LINK_IN_LOG)))
    return link if passwords.demo_links() else None


def register(conn: sqlite3.Connection, *, name: str, email: str, password: str, language: str) -> str | None:
    """A registration while the check is on. Returns the link only in a demo without email.

    A free email gets a new account that waits for its link. A taken one gets no account and
    the same answer: an account that waits for its link gets a new link for this registration,
    a confirmed one gets a letter that somebody tried."""
    row = students.find_by_email(conn, email)
    if row is None:
        row = students.register(conn, name=name, email=email, password=password, confirmed=False)
        return send_link(conn, row, language)
    new_hash = hash_password(password)       # also the same time to answer as for a new account
    if not students.can_sign_in(row):
        return None
    if not confirmed(row):
        return send_link(conn, row, language, name=name, password_hash=new_hash)
    text = i18n.tr(language, "Somebody tried to create a new Helping Desk account with your address ({email}). "
                             "You already have one: sign in, or choose a new password with \"Forgot your "
                             "password?\" on the sign-in page.\n\nIf it was not you, do nothing.", email=row["email"])
    emailer.send(conn, None, row["email"], i18n.tr(language, "[Helping Desk] You already have an account"),
                 i18n.tr(language, "Hello {name},\n\n{text}\n\nHelping Desk\n", name=row["name"], text=text))
    return None


def resend(conn: sqlite3.Connection, email: str, language: str) -> str | None:
    """"Send the link again": only for an account that waits for its link. The answer of the
    site is the same in every case."""
    row = students.find_by_email(conn, email)
    if row is None or confirmed(row) or not students.can_sign_in(row):
        return None
    return send_link(conn, row, language)


def confirm(conn: sqlite3.Connection, token: str) -> sqlite3.Row:
    """Use the link: the address is confirmed, the name and password of its registration are
    kept, every other link of the account stops working. Raises ValueError for an unknown or
    old link. Returns the account."""
    link = conn.execute("SELECT * FROM email_confirmations WHERE token_hash = ?", (_hash(token),)).fetchone()
    if link is None or db.from_iso(link["expires_at"]) <= db.utcnow():
        raise ValueError(DEAD_LINK)
    row = students.get(conn, link["student_id"])
    if row is None or not students.can_sign_in(row):
        raise ValueError(DEAD_LINK)
    conn.execute("""UPDATE students SET email_confirmed_at = ?, name = ?, password_hash = ?, session_key = ?
                    WHERE id = ?""",
                 (db.to_iso(db.utcnow()), link["name"], link["password_hash"], new_session_key(), row["id"]))
    conn.execute("DELETE FROM email_confirmations WHERE student_id = ?", (row["id"],))
    conn.commit()
    return students.get(conn, row["id"])


def confirm_with_google(conn: sqlite3.Connection, row: sqlite3.Row) -> sqlite3.Row:
    """Google has checked the address of an account that was waiting for its link. Its password
    came from a registration nobody confirmed, so it is replaced by a random one: the student
    signs in with Google, or chooses a password with "Forgot your password?"."""
    conn.execute("""UPDATE students SET email_confirmed_at = ?, password_hash = ?, session_key = ?
                    WHERE id = ?""",
                 (db.to_iso(db.utcnow()), hash_password(secrets.token_urlsafe(24)), new_session_key(), row["id"]))
    conn.execute("DELETE FROM email_confirmations WHERE student_id = ?", (row["id"],))
    conn.commit()
    return students.get(conn, row["id"])
