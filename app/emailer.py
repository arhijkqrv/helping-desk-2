"""Email notifications.

Every message is also written to the `notifications` table, so the admin can
see what was sent - or what would have been sent while SMTP is not configured.
"""

import logging
import smtplib
import sqlite3
from email.message import EmailMessage

from app import config, db

log = logging.getLogger("helpdesk.email")


def send(conn: sqlite3.Connection, request_id: int | None, recipient: str,
         subject: str, body: str, *, log_body: str | None = None) -> str:
    """Send one email. Returns "sent", "failed" or "not_configured".
    log_body: what the log keeps instead of the text, e.g. without a secret link."""
    status, error = "not_configured", None
    if config.EMAIL_ENABLED:
        # what the caller has written is saved before the mail server is asked, which may take
        # seconds: Turso gives a transaction only about 5 (app/turso.py)
        conn.commit()
        try:
            message = EmailMessage()
            message["From"] = config.FROM_EMAIL
            message["To"] = recipient
            message["Subject"] = subject
            message.set_content(body)
            if config.SMTP_SECURE:
                server = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=15)
            else:
                server = smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=15)
            with server:
                if not config.SMTP_SECURE:
                    server.starttls()
                server.login(config.SMTP_USER, config.SMTP_PASS)
                server.send_message(message)
            status = "sent"
        except Exception as problem:   # a mail problem must never break the request flow
            status, error = "failed", str(problem)[:300]
            log.warning("Email to %s failed: %s", recipient, problem)

    conn.execute(
        """INSERT INTO notifications (request_id, recipient, subject, body, status, error, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (request_id, recipient, subject, body if log_body is None else log_body, status, error,
         db.to_iso(db.utcnow())))
    conn.commit()
    return status
