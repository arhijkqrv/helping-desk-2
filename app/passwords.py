"""A forgotten password: a one-time link by email, for students and for staff.

1. On the sign-in page somebody types an email and presses "Send link".
2. If an account with that email can sign in, a link with a random secret goes to that address.
   The answer of the site is the same whether the account exists or not, so nobody can find
   out by trying who has an account.
3. The link works once and only for PASSWORD_RESET_MINUTES; a newer link replaces an older one.
   Only a hash of the secret is stored, and the log of emails keeps the text without the link:
   neither the database nor the log lets anybody set a password.
4. A new password signs the account out of every browser (its session key changes) and
   replaces a temporary password.

While no email is set up and DEMO_MODE is on, the link is shown on the page instead, so that
the whole way can be shown at a defense without internet. Never run a real site like that:
anybody could then set the password of an account whose email they know.
"""

import hashlib
import secrets
import sqlite3
from datetime import timedelta

from app import accounts, config, db, emailer, i18n, students

DEAD_LINK = "This link does not work any more. Ask for a new one on the sign-in page."
NO_LINK_IN_LOG = "(the link is not kept in the log)"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _account(conn: sqlite3.Connection, kind: str, account_id: int | None = None,
             email: str | None = None) -> sqlite3.Row | None:
    """A student or a staff account that can sign in, by id or by email."""
    module = students if kind == "student" else accounts
    row = module.get(conn, account_id) if email is None else module.find_by_email(conn, email)
    return row if row is not None and module.can_sign_in(row) else None


def demo_links() -> bool:
    """Show the link on the page instead of sending it (see the top of this file)."""
    return config.DEMO_MODE and not config.EMAIL_ENABLED


def send_link(conn: sqlite3.Connection, kind: str, email: str, language: str) -> str | None:
    """Make a link for the account with this email and send it there.
    Returns the link only when it is shown on the page (demo_links), otherwise None."""
    row = _account(conn, kind, email=email)
    if row is None:
        return None
    token = secrets.token_urlsafe(32)
    now = db.utcnow()
    conn.execute("DELETE FROM password_resets WHERE account = ? AND account_id = ?", (kind, row["id"]))
    conn.execute(
        "INSERT INTO password_resets (account, account_id, token_hash, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
        (kind, row["id"], _hash(token), db.to_iso(now),
         db.to_iso(now + timedelta(minutes=config.PASSWORD_RESET_MINUTES))))
    conn.commit()

    # the secret is in the part after "#": browsers never send that part to a server,
    # so it does not end up in the logs of the site
    link = f"{config.BASE_URL}/reset-password.html#token={token}"

    def letter(address: str) -> str:
        text = i18n.tr(language, "Somebody asked to set a new password for your Helping Desk account ({email}). "
                                 "If it was you, open this link within {minutes} minutes and choose a new "
                                 "password:\n{link}\n\nIf it was not you, do nothing: your password stays as it is.",
                       email=row["email"], minutes=config.PASSWORD_RESET_MINUTES, link=address)
        return i18n.tr(language, "Hello {name},\n\n{text}\n\nHelping Desk\n", name=row["name"], text=text)

    emailer.send(conn, None, row["email"], i18n.tr(language, "[Helping Desk] Set a new password"),
                 letter(link), log_body=letter(i18n.tr(language, NO_LINK_IN_LOG)))
    return link if demo_links() else None


def _find(conn: sqlite3.Connection, token: str) -> tuple[sqlite3.Row, sqlite3.Row]:
    """The stored link and its account. Raises ValueError when the link is unknown,
    used, too old, or its account can not sign in any more."""
    link = conn.execute("SELECT * FROM password_resets WHERE token_hash = ?", (_hash(token),)).fetchone()
    if link is None or db.from_iso(link["expires_at"]) <= db.utcnow():
        raise ValueError(DEAD_LINK)
    row = _account(conn, link["account"], account_id=link["account_id"])
    if row is None:
        raise ValueError(DEAD_LINK)
    return link, row


def check(conn: sqlite3.Connection, token: str) -> dict:
    """What the page needs before the new password is typed: whose account it is."""
    link, row = _find(conn, token)
    return {"account": link["account"], "email": row["email"]}


def set_new_password(conn: sqlite3.Connection, token: str, password: str) -> str:
    """Use the link: store the new password and forget the link. Returns "student" or "staff"."""
    link, row = _find(conn, token)
    if link["account"] == "student":
        students.set_password(conn, row["id"], password)
    else:
        accounts.set_password(conn, row["id"], password, temporary=False)
    conn.execute("DELETE FROM password_resets WHERE account = ? AND account_id = ?", (link["account"], row["id"]))
    conn.commit()
    return link["account"]
