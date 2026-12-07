"""Business logic of the help desk: create a request, answer it, change it, notify people."""

import json
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

from app import attachments, config, db, emailer, i18n, routing, workflow
from app.ai import llm, pipeline, quality

# Letters and digits that are hard to confuse (no O/0, I/1, L).
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
REMOVED_TEXT = "[removed after the retention period]"
AUTOMATIC = "Helping Desk (automatic message)"     # the author of messages the system writes itself


# --------------------------------------------------------------------- helpers
def new_tracking_code(conn: sqlite3.Connection) -> str:
    """Random code such as HD-7KQ2M-X9PRT. Unlike the request number it can not be guessed."""
    while True:
        raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(10))
        code = f"HD-{raw[:5]}-{raw[5:]}"
        if not conn.execute("SELECT 1 FROM requests WHERE tracking_code = ?", (code,)).fetchone():
            return code


def get_request(conn: sqlite3.Connection, request_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()


def add_event(conn: sqlite3.Connection, request_id: int, kind: str, actor: str, message: str,
              *, public: bool = True, at: datetime | None = None) -> None:
    """Add a line to the request history. Public lines are shown to the student."""
    conn.execute(
        """INSERT INTO request_events (request_id, kind, actor, message, public, created_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (request_id, kind, actor, message, int(public), db.to_iso(at or db.utcnow())))


def add_message(conn: sqlite3.Connection, request_id: int, author: str, author_name: str, body: str,
                *, internal: bool = False, at: datetime | None = None, file: dict | None = None) -> None:
    """Add a message to the conversation. author is 'student' or 'staff'.
    `file` = {"name", "type", "size", "stored"} for a message that carries a file (attach_file)."""
    file = file or {}
    conn.execute(
        """INSERT INTO messages (request_id, author, author_name, body, internal, created_at,
                                 file_name, file_type, file_size, file_stored)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (request_id, author, author_name, body, int(internal), db.to_iso(at or db.utcnow()),
         file.get("name"), file.get("type"), file.get("size"), file.get("stored")))


def text_for_ai(row: sqlite3.Row) -> str:
    """What the AI reads: the subject and the description together. When the description was
    not understood, the student's explanation takes its place."""
    description = row["clarification"] or row["problem"]
    return "\n".join(part for part in (row["subject"], description) if part)


def days_until_closed() -> str:
    """After how many days an unanswered question closes the request: "5"."""
    return f"{config.AUTO_CLOSE_AFTER_HOURS / 24:g}"


def unclear_question(name: str, language: str) -> str:
    """The automatic question to a student whose description was not understood,
    in the language of the page the student sent the request from."""
    return i18n.tr(language, "Hello {name}! We could not understand the description of your request, so no "
                   "department has it yet. Please describe the problem in a few words: what happened, where "
                   "and since when. Just reply here. Without an answer the request will be closed in {days} days.",
                   name=name, days=days_until_closed())


def student_language(row: sqlite3.Row) -> str:
    """The language of the emails to the student: the language of the page the request was sent
    from; for older requests, the language the request is written in."""
    if row["ui_language"] in i18n.LANGUAGES:
        return row["ui_language"]
    return row["language"] if row["language"] in i18n.LANGUAGES else "en"


def title_of(row: sqlite3.Row) -> str:
    """The subject; a request sent before subjects existed shows the start of its text."""
    if row["subject"]:
        return row["subject"]
    text = " ".join(row["problem"].split())
    return text if len(text) <= 60 else text[:57].rstrip() + "..."


def category_for(department: str, current: str) -> str:
    """The category of a request that moves to `department`: it stays when that department is
    responsible for it, otherwise it becomes the department's first category. A department
    without categories (possible after a routing change) keeps the request's category."""
    owned = routing.categories_of(department)
    return current if current in owned or not owned else owned[0]


def working_seconds_since(start_iso: str, end: datetime) -> int:
    """Working-day seconds from a stored time to `end`: how long the deadline clock was stopped.
    Days off are not counted, because the deadline does not run on them anyway."""
    return workflow.working_seconds_between(db.from_iso(start_iso), end)


def routed_message(department: str, priority: str, needs_review: bool) -> str:
    label = routing.label(department)
    if needs_review:
        return f"Sent to {label} to check which department should handle it"
    if priority == "Urgent":
        return f"Marked as urgent and sent to {label}"
    return f"Sent to {label}"


# ---------------------------------------------------------------------- create
def create_request(conn: sqlite3.Connection, name: str, email: str, problem: str, *,
                   subject: str | None = None, details: str | None = None,
                   student_id: int | None = None, consent_at: str | None = None,
                   now: datetime | None = None, is_demo: bool = False,
                   consent: bool = False, unclear: bool = False, ui_language: str = "en") -> sqlite3.Row:
    """Run the AI triage and store the request with its first history lines.

    The text is stored exactly as the student wrote it. `consent_at` is the moment the
    student agreed to the data processing (when the account was created); consent=True
    without it means "agreed while sending this request".

    unclear=True: the description does not look like real words and the student sent it
    anyway. The AI's guess is written into the history but not used: the request waits for
    the student's explanation (see explain_unclear) and no department works on it meanwhile.

    ui_language: the language of the page the student used; the emails to the student use it.
    """
    created = now or db.utcnow()
    result = pipeline.triage("\n".join(part for part in (subject, problem) if part))
    if consent_at is None and consent:
        consent_at = db.to_iso(created)
    if unclear:
        language, category, priority, department = config.UNKNOWN_LANGUAGE, "Other", "Low", routing.triage_department()
        flow, needs_review, status, waiting_since = "unclear", False, config.WAITING, db.to_iso(created)
    else:
        language, category, priority, department = result.language, result.category, result.priority, result.department
        flow, needs_review, status, waiting_since = result.workflow, result.needs_review, "New", None
    cursor = conn.execute(
        """INSERT INTO requests (
               tracking_code, name, student_email, problem, language,
               category, priority, department, workflow, needs_review,
               ai_category, ai_priority, ai_confidence, ai_needs_review, ai_source,
               ai_signals, ai_keywords, is_demo, created_at, due_at, consent_at,
               student_id, subject, details, status, waiting_since, unclear, ui_language)
           VALUES (?, ?, ?, ?, ?,  ?, ?, ?, ?, ?,  ?, ?, ?, ?, ?,  ?, ?, ?, ?, ?, ?,  ?, ?, ?, ?, ?, ?, ?)""",
        (new_tracking_code(conn), name, email, problem, language,
         category, priority, department, flow, int(needs_review),
         result.category, result.priority, result.confidence, int(result.needs_review), result.source,
         json.dumps(result.signals), json.dumps(result.keywords, ensure_ascii=False), int(is_demo),
         db.to_iso(created), db.to_iso(workflow.due_at(created, priority)), consent_at,
         student_id, subject, details, status, waiting_since, int(unclear), ui_language))
    request_id = cursor.lastrowid

    add_event(conn, request_id, "submitted", "Student", "Request submitted", at=created)
    if unclear:
        add_event(conn, request_id, "classified", "AI",
                  f"Text check: the description does not look like real words. The AI's guess "
                  f"({result.category}, {result.confidence:.0%} confident) was not used", public=False, at=created)
        add_event(conn, request_id, "unclear", "System",
                  "We could not understand the description: the student was asked to describe the problem",
                  at=created)
        add_message(conn, request_id, "staff", AUTOMATIC, unclear_question(name, ui_language), at=created)
    else:
        details = f"AI triage: {result.category} ({result.confidence:.0%} confident), priority {result.priority}"
        if result.signals:
            details += f" - {', '.join(result.signals)}"
        add_event(conn, request_id, "classified", "AI", details, public=False, at=created)
        add_event(conn, request_id, "routed", "AI",
                  routed_message(result.department, result.priority, result.needs_review), at=created)
    # what the student sees on the confirmation page (the automatic question too) is not news
    conn.execute("""UPDATE requests SET student_seen_message =
                        (SELECT COALESCE(MAX(id), 0) FROM messages WHERE request_id = ?) WHERE id = ?""",
                 (request_id, request_id))
    conn.commit()
    return get_request(conn, request_id)


def delete_request(conn: sqlite3.Connection, request_id: int) -> None:
    """Remove a demo request with everything that belongs to it; the caller commits. The history,
    the messages and the emails go with the row, the files (on the disk, or in Turso) are removed here.
    Requests of students are never deleted: their personal data is removed after RETENTION_DAYS."""
    for message in conn.execute("SELECT file_stored FROM messages WHERE request_id = ? "
                                "AND file_stored IS NOT NULL", (request_id,)).fetchall():
        attachments.remove(message["file_stored"], conn)
    conn.execute("DELETE FROM requests WHERE id = ?", (request_id,))


def process_new_request(request_id: int) -> None:
    """Runs after the student got the answer: optional LLM step, then the emails."""
    with closing(db.connect()) as conn:
        row = get_request(conn, request_id)
        if row is None:
            return
        if row["unclear"]:
            notify_student(conn, row, "unclear")     # no department gets a text nobody can read
            return
        if llm.enabled():
            row = apply_llm_answer(conn, row, llm.analyse(text_for_ai(row)))
        notify_new_request(conn, row)


def apply_llm_answer(conn: sqlite3.Connection, row: sqlite3.Row, answer: dict | None) -> sqlite3.Row:
    """Store the LLM summary and, for uncertain requests, its second opinion."""
    if not answer:
        return row
    if answer.get("summary"):
        conn.execute("UPDATE requests SET ai_summary = ? WHERE id = ?", (answer["summary"], row["id"]))

    if row["needs_review"] and row["status"] == "New":
        first = pipeline.triage(text_for_ai(row))
        second = pipeline.with_second_opinion(first, text_for_ai(row), answer)
        if second.source == "llm":
            created = db.from_iso(row["created_at"])
            conn.execute(
                """UPDATE requests SET category = ?, priority = ?, department = ?, workflow = ?,
                       needs_review = 0, ai_category = ?, ai_priority = ?, ai_source = 'llm', due_at = ?
                   WHERE id = ?""",
                (second.category, second.priority, second.department, second.workflow,
                 second.category, second.priority,
                 db.to_iso(workflow.due_at(created, second.priority)), row["id"]))
            add_event(conn, row["id"], "classified", "AI",
                      f"LLM second opinion: {second.category}, priority {second.priority}", public=False)
            add_event(conn, row["id"], "routed", "AI",
                      routed_message(second.department, second.priority, False))
    conn.commit()
    return get_request(conn, row["id"])


# ---------------------------------------------------------------------- update
def update_request(conn: sqlite3.Connection, row: sqlite3.Row, actor: str, *,
                   status: str | None = None, priority: str | None = None,
                   department: str | None = None, now: datetime | None = None,
                   note: str | None = None, staff_id: int | None = None) -> tuple[sqlite3.Row, list[str]]:
    """Change status, priority or department. Returns the new row and the notifications to send.

    `actor` is the name written into the history; `staff_id` is the account of that person
    (None for the student and for the system). `note` replaces the standard history line
    of a status change. Raises ValueError with a readable message when the change is not allowed.
    """
    now = now or db.utcnow()
    now_iso = db.to_iso(now)
    changes: dict[str, object] = {}
    notices: list[str] = []
    needs_review = bool(row["needs_review"])
    unclear = bool(row["unclear"])
    final_priority = row["priority"]
    paused = row["paused_seconds"]

    if department is not None:
        if department not in config.DEPARTMENTS:
            raise ValueError("Unknown department.")
        target_category = category_for(department, row["category"])
        if department != row["department"]:
            # the owner stays in the old department: the new one decides who takes the request;
            # a person who moves an unclear request has understood it
            changes.update(department=department, category=target_category, needs_review=0, assignee_id=None,
                           unclear=0)
            add_event(conn, row["id"], "reassigned", actor,
                      f"Moved from {routing.label(row['department'])} "
                      f"to {routing.label(department)}", at=now)
            notices.append("reassigned")
            needs_review = unclear = False
        elif needs_review:
            # the support desk confirms that the request really belongs to it
            changes.update(category=target_category, needs_review=0)
            add_event(conn, row["id"], "confirmed", actor, "Category confirmed after manual review",
                      public=False, at=now)
            needs_review = False

    if priority is not None and priority != row["priority"]:
        if priority not in config.PRIORITIES:
            raise ValueError("Invalid priority.")
        final_priority = priority
        changes["priority"] = priority
        add_event(conn, row["id"], "priority_changed", actor,
                  f"Priority changed from {row['priority']} to {priority}", public=False, at=now)

    if status is not None and status != row["status"]:
        if status not in config.STATUSES:
            raise ValueError("Invalid status.")
        changes["status"] = status
        label = routing.label(changes.get("department", row["department"]))

        # The deadline clock does not run while we wait for the student
        # and while the request is resolved: add that time to the pause.
        if row["status"] == config.WAITING and row["waiting_since"]:
            paused += working_seconds_since(row["waiting_since"], now)
            changes.update(waiting_since=None, reminded_at=None)
        if row["status"] == "Resolved" and row["resolved_at"]:
            paused += working_seconds_since(row["resolved_at"], now)

        if status != "New" and staff_id is not None and row["assignee_id"] is None and "department" not in changes:
            take(conn, row, staff_id, actor, now)

        if status == "New":
            changes.update(started_at=None, resolved_at=None)
            message = "Request moved back to the queue"
        elif status == "In Progress":
            changes.update(started_at=row["started_at"] or now_iso, resolved_at=None)
            message = {"Resolved": "Request reopened", config.WAITING: "Back in progress"}.get(
                row["status"], f"{label} started working on it")
        elif status == config.WAITING:
            changes.update(started_at=row["started_at"] or now_iso, resolved_at=None,
                           waiting_since=now_iso, reminded_at=None)
            message = f"{label} is waiting for the student's answer"
        else:
            changes.update(started_at=row["started_at"] or now_iso, resolved_at=now_iso)
            message = "Request resolved"
            notices.append("resolved")
        add_event(conn, row["id"], "status", actor, note or message, at=now)

        if needs_review and status != "New":
            # the support desk took a request that was waiting for review: it owns it now
            changes.update(needs_review=0, category=category_for(row["department"], row["category"]))
            needs_review = False

    if not changes:
        return row, []

    # deadline = creation time + time allowed for the priority + time the clock was stopped,
    # counted on working days (app/workflow.py)
    due = workflow.due_at(db.from_iso(row["created_at"]), final_priority, paused)
    changes.update(paused_seconds=paused, due_at=db.to_iso(due),
                   workflow=workflow.choose_workflow(final_priority, needs_review, unclear))
    assignments = ", ".join(f"{column} = ?" for column in changes)
    conn.execute(f"UPDATE requests SET {assignments} WHERE id = ?", (*changes.values(), row["id"]))
    conn.commit()
    return get_request(conn, row["id"]), notices


# ------------------------------------------------------------------- ownership
def take(conn: sqlite3.Connection, row: sqlite3.Row, staff_id: int, actor: str, now: datetime) -> None:
    """Workflow rule: whoever starts working on a request that nobody owns becomes its owner."""
    conn.execute("UPDATE requests SET assignee_id = ? WHERE id = ?", (staff_id, row["id"]))
    add_event(conn, row["id"], "assigned", actor, f"{actor} took the request", public=False, at=now)


def assign_request(conn: sqlite3.Connection, row: sqlite3.Row, actor: str, assignee: sqlite3.Row | None, *,
                   by_id: int | None = None, now: datetime | None = None) -> tuple[sqlite3.Row, list[str]]:
    """Give the request to a person (a row of the staff table) or, with None, to nobody.

    `by_id` is the account that makes the change: taking a request yourself sends no email.
    """
    now = now or db.utcnow()
    new_id = assignee["id"] if assignee else None
    if new_id == row["assignee_id"]:
        return row, []
    if assignee is None:
        conn.execute("UPDATE requests SET assignee_id = NULL WHERE id = ?", (row["id"],))
        add_event(conn, row["id"], "assigned", actor, "Free again: nobody owns the request",
                  public=False, at=now)
    elif not (assignee["is_admin"] or assignee["department"] == row["department"]):
        raise ValueError("This person does not work in the department of the request.")
    elif new_id == by_id:
        take(conn, row, new_id, actor, now)
    else:
        conn.execute("UPDATE requests SET assignee_id = ? WHERE id = ?", (new_id, row["id"]))
        add_event(conn, row["id"], "assigned", actor, f"Assigned to {assignee['name']}", public=False, at=now)
    conn.commit()
    notices = ["assigned"] if new_id is not None and new_id != by_id else []
    return get_request(conn, row["id"]), notices


def release_requests(conn: sqlite3.Connection, staff_id: int, actor: str, reason: str, *,
                     keep_department: str | None = None, now: datetime | None = None) -> int:
    """The open requests of a person become free again, so that they do not hang on somebody
    who can no longer answer. With keep_department the requests of that department stay."""
    query, params = "SELECT id FROM requests WHERE assignee_id = ? AND status != 'Resolved'", [staff_id]
    if keep_department is not None:
        query += " AND department != ?"
        params.append(keep_department)
    rows = conn.execute(query, params).fetchall()
    for row in rows:
        conn.execute("UPDATE requests SET assignee_id = NULL WHERE id = ?", (row["id"],))
        add_event(conn, row["id"], "assigned", actor, f"Free again: {reason}", public=False, at=now)
    return len(rows)


def staff_names(conn: sqlite3.Connection) -> dict[int, str]:
    """id -> name of every account, to show who owns a request."""
    return {row["id"]: row["name"] for row in conn.execute("SELECT id, name FROM staff")}


# ---------------------------------------------------------------- conversation
def staff_reply(conn: sqlite3.Connection, row: sqlite3.Row, staff_name: str, body: str, *,
                internal: bool = False, then: str | None = None, now: datetime | None = None,
                staff_id: int | None = None, file: dict | None = None) -> tuple[sqlite3.Row, list[str]]:
    """An answer of staff to the student, or an internal note.

    then = "wait"    -> status "Waiting for student" (the deadline clock stops)
    then = "resolve" -> status "Resolved"
    staff_id = the account of the person who writes (the name alone goes into the history)
    """
    if then not in (None, "wait", "resolve"):
        raise ValueError("Unknown follow-up action.")
    now = now or db.utcnow()
    add_message(conn, row["id"], "staff", staff_name, body, internal=internal, at=now, file=file)

    if internal:
        add_event(conn, row["id"], "note", staff_name, "Internal note added", public=False, at=now)
        conn.commit()
        return get_request(conn, row["id"]), []

    if staff_id is not None and row["assignee_id"] is None:
        take(conn, row, staff_id, staff_name, now)
    if file:
        add_event(conn, row["id"], "reply", staff_name, f"{routing.label(row['department'])} attached a file", at=now)
    else:
        add_event(conn, row["id"], "reply", staff_name, f"{routing.label(row['department'])} answered", at=now)
    if row["first_reply_at"] is None:
        conn.execute("UPDATE requests SET first_reply_at = ? WHERE id = ?", (db.to_iso(now), row["id"]))
    conn.commit()
    row = get_request(conn, row["id"])

    target = {"wait": config.WAITING, "resolve": "Resolved"}.get(then)
    if target is None and row["status"] == "New":
        target = "In Progress"     # an answer means the work has started
    notices = ["reply"]
    if target and target != row["status"]:
        row, more = update_request(conn, row, staff_name, status=target, now=now, staff_id=staff_id)
        notices += more
    return row, notices


def student_reply(conn: sqlite3.Connection, row: sqlite3.Row, body: str,
                  now: datetime | None = None, file: dict | None = None) -> tuple[sqlite3.Row, list[str]]:
    """The student writes in the conversation. If the desk was waiting, work continues."""
    if row["status"] == "Resolved":
        raise ValueError('This request is closed. To continue, press "The problem is not solved".')
    now = now or db.utcnow()
    add_message(conn, row["id"], "student", row["name"], body, at=now, file=file)
    if file:
        add_event(conn, row["id"], "reply", "Student", "The student attached a file", at=now)
    else:
        add_event(conn, row["id"], "reply", "Student", "The student answered", at=now)
    conn.commit()
    row = get_request(conn, row["id"])
    if row["unclear"] and row["status"] == config.WAITING:
        return explain_unclear(conn, row, body, now)
    if row["status"] == config.WAITING:
        row, _ = update_request(conn, row, "Student", status="In Progress", now=now,
                                note="Back in progress after the student's answer")
    return row, ["student_reply"]


def explain_unclear(conn: sqlite3.Connection, row: sqlite3.Row, body: str,
                    now: datetime) -> tuple[sqlite3.Row, list[str]]:
    """The student answered the automatic question of an unclear request.

    A clear answer is read by the AI (with the subject) and the request is routed like a new
    one; the answer is kept as the explanation. An answer that does not look like real words
    either goes to a person of the manual-check desk. The waiting time does not count
    against the deadline.
    """
    paused = row["paused_seconds"] + working_seconds_since(row["waiting_since"], now)
    changes: dict[str, object] = {"status": "New", "waiting_since": None, "reminded_at": None,
                                  "paused_seconds": paused}
    if quality.looks_unclear(body):
        priority, notices = row["priority"], ["student_reply"]
        add_event(conn, row["id"], "unclear", "System",
                  "The answer could not be understood either: a person will look at the request", at=now)
    else:
        result = pipeline.triage("\n".join(part for part in (row["subject"], body) if part))
        priority, notices = result.priority, ["explained"]
        changes.update(
            unclear=0, clarification=body, language=result.language, category=result.category,
            priority=result.priority, department=result.department, workflow=result.workflow,
            needs_review=int(result.needs_review),
            # the AI's answer on the explanation counts as its first answer: its guess on the
            # unclear text was never used
            ai_category=result.category, ai_priority=result.priority, ai_confidence=result.confidence,
            ai_needs_review=int(result.needs_review), ai_source=result.source,
            ai_signals=json.dumps(result.signals), ai_keywords=json.dumps(result.keywords, ensure_ascii=False))
        details = (f"AI triage of the explanation: {result.category} ({result.confidence:.0%} confident), "
                   f"priority {result.priority}")
        if result.signals:
            details += f" - {', '.join(result.signals)}"
        add_event(conn, row["id"], "classified", "AI", details, public=False, at=now)
        add_event(conn, row["id"], "routed", "AI",
                  routed_message(result.department, result.priority, result.needs_review), at=now)
    due = workflow.due_at(db.from_iso(row["created_at"]), priority, paused)
    changes["due_at"] = db.to_iso(due)
    assignments = ", ".join(f"{column} = ?" for column in changes)
    conn.execute(f"UPDATE requests SET {assignments} WHERE id = ?", (*changes.values(), row["id"]))
    conn.commit()
    return get_request(conn, row["id"]), notices


def rate_request(conn: sqlite3.Connection, row: sqlite3.Row, rating: int, comment: str | None,
                 now: datetime | None = None) -> sqlite3.Row:
    """The student rates the answer from 1 to 5 after the request is resolved."""
    if row["status"] != "Resolved":
        raise ValueError("You can rate the answer after the request is resolved.")
    if row["rating"] is not None:
        raise ValueError("This request already has a rating.")
    now = now or db.utcnow()
    conn.execute("UPDATE requests SET rating = ?, rating_comment = ?, rated_at = ? WHERE id = ?",
                 (rating, comment or None, db.to_iso(now), row["id"]))
    add_event(conn, row["id"], "rating", "Student", f"The student rated the answer: {rating} of 5", at=now)
    conn.commit()
    return get_request(conn, row["id"])


def can_reopen(row: sqlite3.Row, now: datetime) -> bool:
    if row["status"] != "Resolved" or not row["resolved_at"] or row["anonymised_at"]:
        return False
    return now - db.from_iso(row["resolved_at"]) <= timedelta(days=config.REOPEN_WINDOW_DAYS)


def reopen_request(conn: sqlite3.Connection, row: sqlite3.Row, body: str,
                   now: datetime | None = None) -> tuple[sqlite3.Row, list[str]]:
    """The student says the problem is not solved: the request goes back to work."""
    now = now or db.utcnow()
    if row["status"] != "Resolved":
        raise ValueError("Only a resolved request can be reopened.")
    if not can_reopen(row, now):
        raise ValueError(f"This request was closed more than {config.REOPEN_WINDOW_DAYS:g} days ago. "
                         "Please send a new request.")
    add_message(conn, row["id"], "student", row["name"], body, at=now)
    conn.execute(
        """UPDATE requests SET reopened_count = reopened_count + 1,
               rating = NULL, rating_comment = NULL, rated_at = NULL WHERE id = ?""", (row["id"],))
    conn.commit()
    row, _ = update_request(conn, get_request(conn, row["id"]), "Student", status="In Progress", now=now,
                            note="The student reopened the request: the problem is not solved")
    return row, ["reopened"]


def attach_file(conn: sqlite3.Connection, row: sqlite3.Row, author: str, file_name: str, data: bytes, *,
                staff_name: str = "", staff_id: int | None = None, internal: bool = False,
                then: str | None = None, now: datetime | None = None) -> tuple[sqlite3.Row, list[str]]:
    """A file in the conversation (app/attachments.py): a message "📎 name" that carries it.
    It works like any answer of its author: a file of the student ends the waiting for the
    student, a file of staff is an answer the student sees (unless it is an internal note).
    Raises ValueError for a file that is not PNG, JPG or PDF, or one file too many."""
    content_type, extension = attachments.kind_of(data)
    files = conn.execute("SELECT COUNT(*) FROM messages WHERE request_id = ? AND file_stored IS NOT NULL",
                         (row["id"],)).fetchone()[0]
    if files >= config.ATTACHMENTS_PER_REQUEST:
        raise ValueError(f"A request can have at most {config.ATTACHMENTS_PER_REQUEST} files.")
    name = attachments.clean_name(file_name, extension)
    file = {"name": name, "type": content_type, "size": len(data), "stored": attachments.save(data, extension)}
    try:
        if author == "student" and row["unclear"] and row["status"] == config.WAITING:
            # a file does not explain the problem in words: the request keeps waiting for the text
            add_message(conn, row["id"], "student", row["name"], f"📎 {name}", at=now, file=file)
            add_event(conn, row["id"], "reply", "Student", "The student attached a file", at=now)
            conn.commit()
            return get_request(conn, row["id"]), []
        if author == "student":
            return student_reply(conn, row, f"📎 {name}", now=now, file=file)
        return staff_reply(conn, row, staff_name, f"📎 {name}", internal=internal, then=then, now=now,
                           staff_id=staff_id, file=file)
    except Exception:
        conn.rollback()                             # nothing of the failed answer is kept:
        attachments.remove(file["stored"])          # no message was written, no file without one
        raise


def list_messages(conn: sqlite3.Connection, row: sqlite3.Row, *, for_student: bool,
                  language: str = "en") -> list[dict]:
    """The conversation. Students never get internal notes or staff account names.
    `language` is the language of the page: the names the system writes are translated."""
    query = "SELECT * FROM messages WHERE request_id = ?"
    if for_student:
        query += " AND internal = 0"
    messages = []
    for message in conn.execute(query + " ORDER BY created_at, id", (row["id"],)):
        staff = message["author"] == "staff"
        name = message["author_name"]
        if name == AUTOMATIC:
            name = i18n.translate(AUTOMATIC, language)
        elif for_student and staff:
            name = i18n.name("department", routing.label(row["department"]), language)
        item = {"author": message["author"], "name": name, "body": message["body"],
                "internal": bool(message["internal"]), "at": message["created_at"]}
        if message["file_stored"]:
            # each side opens the file through its own checks (app/attachments.py)
            url = (f"/api/track/{row['tracking_code']}/files/{message['id']}" if for_student
                   else f"/api/department/requests/{row['id']}/files/{message['id']}")
            item["file"] = {"name": message["file_name"], "type": message["file_type"],
                            "size": message["file_size"], "url": url}
        messages.append(item)
    return messages


def message_stats(conn: sqlite3.Connection) -> dict[int, dict]:
    """For every request: how many messages it has and who wrote the last public one."""
    stats: dict[int, dict] = {}
    for message in conn.execute("SELECT request_id, author, internal FROM messages ORDER BY created_at, id"):
        entry = stats.setdefault(message["request_id"], {"messages": 0, "notes": 0, "last": None})
        if message["internal"]:
            entry["notes"] += 1
        else:
            entry["messages"] += 1
            entry["last"] = message["author"]
    return stats


# ------------------------------------------------------------------ automation
def escalate_overdue(now: datetime | None = None) -> int:
    """Flag open requests whose deadline has passed and tell the admin."""
    now = now or db.utcnow()
    with closing(db.connect()) as conn:
        rows = workflow.find_overdue(conn, db.to_iso(now))
        for row in rows:
            conn.execute("UPDATE requests SET escalated_at = ? WHERE id = ?", (db.to_iso(now), row["id"]))
            add_event(conn, row["id"], "escalated", "System",
                      "Response deadline passed - escalated to the help desk admin",
                      public=False, at=now)
        conn.commit()
        for row in rows:
            notify_escalated(conn, row)
        return len(rows)


def remind_waiting_students(now: datetime | None = None) -> int:
    """Remind students who have not answered the desk's question for a while."""
    now = now or db.utcnow()
    cutoff = db.to_iso(now - timedelta(hours=config.REMIND_STUDENT_AFTER_HOURS))
    with closing(db.connect()) as conn:
        rows = conn.execute(
            "SELECT * FROM requests WHERE status = ? AND reminded_at IS NULL AND waiting_since <= ?",
            (config.WAITING, cutoff)).fetchall()
        for row in rows:
            conn.execute("UPDATE requests SET reminded_at = ? WHERE id = ?", (db.to_iso(now), row["id"]))
            add_event(conn, row["id"], "reminder", "System",
                      "Reminder sent: the desk is waiting for the student's answer", at=now)
        conn.commit()
        for row in rows:
            notify_student(conn, row, "reminder")
        return len(rows)


def close_unanswered(now: datetime | None = None) -> int:
    """Close requests where the student never answered the desk's question."""
    now = now or db.utcnow()
    cutoff = db.to_iso(now - timedelta(hours=config.AUTO_CLOSE_AFTER_HOURS))
    with closing(db.connect()) as conn:
        rows = conn.execute("SELECT * FROM requests WHERE status = ? AND waiting_since <= ?",
                            (config.WAITING, cutoff)).fetchall()
        for row in rows:
            update_request(
                conn, row, "System", status="Resolved", now=now,
                note=f"Closed automatically: no answer from the student for {config.AUTO_CLOSE_AFTER_HOURS:g} hours")
            notify_student(conn, row, "auto_closed")
        return len(rows)


def remove_old_personal_data(now: datetime | None = None) -> int:
    """Privacy: after the retention period keep the statistics, remove the person."""
    if not config.RETENTION_DAYS:
        return 0
    now = now or db.utcnow()
    cutoff = db.to_iso(now - timedelta(days=config.RETENTION_DAYS))
    with closing(db.connect()) as conn:
        rows = conn.execute(
            "SELECT id FROM requests WHERE status = 'Resolved' AND anonymised_at IS NULL AND resolved_at <= ?",
            (cutoff,)).fetchall()
        for row in rows:
            conn.execute(
                """UPDATE requests SET name = 'Removed', student_email = '', problem = ?, subject = NULL,
                       details = NULL, ai_summary = NULL, ai_keywords = '[]', rating_comment = NULL,
                       anonymised_at = ? WHERE id = ?""",
                (REMOVED_TEXT, db.to_iso(now), row["id"]))
            for message in conn.execute("SELECT file_stored FROM messages WHERE request_id = ? "
                                        "AND file_stored IS NOT NULL", (row["id"],)).fetchall():
                attachments.remove(message["file_stored"], conn)  # the files go with the messages
            conn.execute("DELETE FROM messages WHERE request_id = ?", (row["id"],))
            conn.execute("DELETE FROM notifications WHERE request_id = ?", (row["id"],))
            add_event(conn, row["id"], "anonymised", "System",
                      "Personal data removed after the retention period", public=False, at=now)
        conn.commit()
        return len(rows)


def run_automations(now: datetime | None = None) -> dict[str, int]:
    """Everything the system does on its own. The server calls this once a minute."""
    return {
        "escalated": escalate_overdue(now),
        "reminded": remind_waiting_students(now),
        "closed": close_unanswered(now),
        "anonymised": remove_old_personal_data(now),
    }


# --------------------------------------------------------------- notifications
def department_email(conn: sqlite3.Connection, name: str) -> str | None:
    row = conn.execute("SELECT email FROM departments WHERE name = ?", (name,)).fetchone()
    return row["email"] if row else None


def owner_email(conn: sqlite3.Connection, row: sqlite3.Row) -> str | None:
    """The address of the person who owns the request, while that account is switched on."""
    owner = conn.execute("SELECT email FROM staff WHERE id = ? AND active = 1", (row["assignee_id"],)).fetchone()
    return owner["email"] if owner else None


def tracking_link(row: sqlite3.Row) -> str:
    return f"{config.BASE_URL}/track.html?code={row['tracking_code']}"


def last_message(conn: sqlite3.Connection, request_id: int, author: str) -> str:
    row = conn.execute(
        "SELECT body FROM messages WHERE request_id = ? AND author = ? AND internal = 0 ORDER BY id DESC LIMIT 1",
        (request_id, author)).fetchone()
    return row["body"] if row else ""


def notify_new_request(conn: sqlite3.Connection, row: sqlite3.Row) -> None:
    if row["is_demo"]:
        return   # demo data never sends email
    urgent = row["workflow"] == "urgent_escalation"
    label = routing.label(row["department"])
    subject = f"[Helping Desk] {'[URGENT] ' if urgent else ''}New {row['category']} request #{row['id']}"
    body = (
        f"New student request\n\n"
        f"Request: #{row['id']}\n"
        f"Subject: {title_of(row)}\n"
        f"Student: {row['name']} <{row['student_email']}>\n"
        f"Category: {row['category']} (AI confidence {row['ai_confidence']:.0%})\n"
        f"Priority: {row['priority']}\n"
        f"Workflow: {config.WORKFLOWS[row['workflow']]['label']}\n"
        f"Answer due: {workflow.local_text(row['due_at'])}\n\n"
        f"Problem:\n{row['problem']}\n\n"
        + (f"The student's explanation:\n{row['clarification']}\n\n" if row["clarification"] else "")
        + (f"Additional details:\n{row['details']}\n\n" if row["details"] else "")
        + f"Open the dashboard: {config.BASE_URL}/dashboard.html\n"
    )
    recipients = [department_email(conn, row["department"])]
    if urgent:
        recipients.append(department_email(conn, config.ADMIN_NAME))
    for recipient in dict.fromkeys(r for r in recipients if r):
        emailer.send(conn, row["id"], recipient, subject, body)

    # the student gets the confirmation in the language of the page the request was sent from
    language = student_language(row)
    text = i18n.tr(language, 'Your request "{title}" has been received and sent to {department}.\n\n'
                   "Request ID: {code}\nExpected answer: by {due}\n"
                   "Follow the status and read the answers here: {link}",
                   title=title_of(row), department=label, code=row["tracking_code"],
                   due=workflow.local_text(row["due_at"]), link=tracking_link(row))
    emailer.send(conn, row["id"], row["student_email"],
                 i18n.tr(language, "[Helping Desk] We received your request ({code})", code=row["tracking_code"]),
                 i18n.tr(language, "Hello {name},\n\n{text}\n\nHelping Desk\n", name=row["name"], text=text))


def notify_student(conn: sqlite3.Connection, row: sqlite3.Row, kind: str) -> None:
    """Emails to the student: an answer, a resolution, a reminder, an automatic closing,
    a question about a description that was not understood. They are written in the language
    of the page the student sent the request from (app/i18n.py)."""
    if row["is_demo"] or not row["student_email"]:
        return
    language = student_language(row)
    values = {"department": routing.label(row["department"]), "code": row["tracking_code"],
              "link": tracking_link(row), "title": title_of(row)}
    if kind == "unclear":
        subject = "[Helping Desk] Please describe your request ({code})"
        text = ('We could not understand the description of your request "{title}", so no department has it yet.\n'
                "Please describe the problem in a few words: what happened, where and since when.\n\n"
                "Reply here: {link}\nWithout an answer the request will be closed automatically in {days} days.")
        values["days"] = days_until_closed()
    elif kind == "reply":
        subject = "[Helping Desk] New answer to your request {code}"
        text = ("{department} answered your request:\n\n{answer}\n\nThe request is now marked as resolved. "
                "Please rate the answer: {link}" if row["status"] == "Resolved"
                else "{department} answered your request:\n\n{answer}\n\nRead and reply here: {link}")
        values["answer"] = last_message(conn, row["id"], "staff")
    elif kind == "resolved":
        subject = "[Helping Desk] Your request {code} is resolved"
        text = ("{department} marked your request as resolved.\n"
                "Please rate the answer, or tell us if the problem is not solved: {link}")
    elif kind == "reminder":
        subject = "[Helping Desk] We are waiting for your answer ({code})"
        text = ("{department} asked you a question and is waiting for your answer.\n"
                "Without an answer the request will be closed automatically.\n\nReply here: {link}")
    else:   # auto_closed
        subject = "[Helping Desk] Your request {code} was closed"
        text = ("We did not get an answer to our question, so the request was closed.\n"
                "If you still need help, reopen it here: {link}")
    emailer.send(conn, row["id"], row["student_email"], i18n.tr(language, subject, **values),
                 i18n.tr(language, "Hello {name},\n\n{text}\n\nHelping Desk\n", name=row["name"],
                         text=i18n.tr(language, text, **values)))


def notify_department(conn: sqlite3.Connection, row: sqlite3.Row, kind: str) -> None:
    """Emails to the department mailbox and to the owner of the request:
    a request was moved to the department, the student wrote or reopened."""
    recipients = [r for r in (department_email(conn, row["department"]), owner_email(conn, row)) if r]
    if row["is_demo"] or not recipients:
        return
    if kind == "reassigned":
        subject = f"[Helping Desk] Request #{row['id']} was moved to your department"
        text = (f"Request #{row['id']} from {row['name']} was reassigned to "
                f"{routing.label(row['department'])}.\n\n"
                f"Priority: {row['priority']}\nAnswer due: {workflow.local_text(row['due_at'])}\n\n"
                f"Problem:\n{row['problem']}")
    else:   # student_reply, reopened
        action = "reopened the request" if kind == "reopened" else "answered"
        subject = f"[Helping Desk] The student {action}: #{row['id']}"
        text = (f"{row['name']} {action}:\n\n{last_message(conn, row['id'], 'student')}\n\n"
                f"Answer due: {workflow.local_text(row['due_at'])}")
    for recipient in dict.fromkeys(recipients):
        emailer.send(conn, row["id"], recipient, subject,
                     f"{text}\n\nOpen the dashboard: {config.BASE_URL}/dashboard.html\n")


def notify_owner(conn: sqlite3.Connection, row: sqlite3.Row) -> None:
    """Email to a person who was given a request by somebody else."""
    recipient = owner_email(conn, row)
    if row["is_demo"] or not recipient:
        return
    emailer.send(
        conn, row["id"], recipient, f"[Helping Desk] Request #{row['id']} was assigned to you",
        f"Request #{row['id']} from {row['name']} is yours now.\n\n"
        f"Priority: {row['priority']}\nAnswer due: {workflow.local_text(row['due_at'])}\n\n"
        f"Problem:\n{row['problem']}\n\n"
        f"Open the dashboard: {config.BASE_URL}/dashboard.html\n")


def notify_after_update(request_id: int, notices: list[str]) -> None:
    """Send the emails that belong to a change (runs in the background)."""
    with closing(db.connect()) as conn:
        row = get_request(conn, request_id)
        if row is None:
            return
        if "explained" in notices:
            notify_new_request(conn, row)      # for the department it is a new request now
        if "reassigned" in notices:
            notify_department(conn, row, "reassigned")
        if "assigned" in notices:
            notify_owner(conn, row)
        if "reply" in notices:
            notify_student(conn, row, "reply")        # also says so when the request was resolved
        elif "resolved" in notices:
            notify_student(conn, row, "resolved")
        for kind in ("student_reply", "reopened"):
            if kind in notices:
                notify_department(conn, row, kind)


def notify_escalated(conn: sqlite3.Connection, row: sqlite3.Row) -> None:
    if row["is_demo"]:
        return
    subject = f"[Helping Desk] Overdue: request #{row['id']} ({row['priority']})"
    body = (
        f"Request #{row['id']} from {row['name']} passed its response deadline.\n\n"
        f"Department: {routing.label(row['department'])}\n"
        f"Priority: {row['priority']}\nWas due: {workflow.local_text(row['due_at'])}\n\n"
        f"Problem:\n{row['problem']}\n\n"
        f"Open the dashboard: {config.BASE_URL}/dashboard.html\n"
    )
    recipients = [department_email(conn, config.ADMIN_NAME), department_email(conn, row["department"]),
                  owner_email(conn, row)]
    for recipient in dict.fromkeys(r for r in recipients if r):
        emailer.send(conn, row["id"], recipient, subject, body)


# --------------------------------------------------------------- serialization
def is_overdue(row: sqlite3.Row, now: datetime) -> bool:
    """Past the deadline. The clock is stopped for resolved requests and while we wait for the student."""
    return row["status"] not in ("Resolved", config.WAITING) and db.from_iso(row["due_at"]) < now


def staff_view(row: sqlite3.Row, now: datetime, stats: dict | None = None,
               names: dict[int, str] | None = None) -> dict:
    """Everything a department sees about a request. `names` comes from staff_names()."""
    stats = stats or {"messages": 0, "notes": 0, "last": None}
    return {
        "id": row["id"],
        "trackingCode": row["tracking_code"],
        "name": row["name"],
        "studentEmail": row["student_email"],
        "hasAccount": row["student_id"] is not None,      # sent by a signed-in student
        "subject": row["subject"],
        "title": title_of(row),
        "problem": row["problem"],
        "details": row["details"],
        "unclear": bool(row["unclear"]),                    # the description does not look like real words
        "clarification": row["clarification"],              # the student's explanation of an unclear request
        "language": row["language"],
        "languageLabel": config.LANGUAGES.get(row["language"], "Language not recognised"),
        "category": row["category"],
        "priority": row["priority"],
        "department": row["department"],
        "departmentLabel": routing.label(row["department"]),
        "workflow": row["workflow"],
        "workflowLabel": config.WORKFLOWS[row["workflow"]]["label"],
        "status": row["status"],
        "needsReview": bool(row["needs_review"]),
        "assigneeId": row["assignee_id"],                       # the person who owns the request
        "assigneeName": (names or {}).get(row["assignee_id"]),
        "ai": {
            "category": row["ai_category"],
            "priority": row["ai_priority"],
            "confidence": round(row["ai_confidence"], 3),
            "source": row["ai_source"],
            "signals": json.loads(row["ai_signals"]),
            "keywords": json.loads(row["ai_keywords"]),
            "summary": row["ai_summary"],
        },
        "createdAt": row["created_at"],
        "dueAt": row["due_at"],
        "startedAt": row["started_at"],
        "firstReplyAt": row["first_reply_at"],
        "waitingSince": row["waiting_since"],
        "resolvedAt": row["resolved_at"],
        "escalatedAt": row["escalated_at"],
        "overdue": is_overdue(row, now),
        "messageCount": stats["messages"],
        "noteCount": stats["notes"],
        # the student wrote last and nobody has answered yet
        "awaitingStaff": stats["last"] == "student" and row["status"] != "Resolved",
        "rating": row["rating"],
        "ratingComment": row["rating_comment"],
        "reopenedCount": row["reopened_count"],
        "anonymised": bool(row["anonymised_at"]),
        "isDemo": bool(row["is_demo"]),
    }


def public_view(conn: sqlite3.Connection, row: sqlite3.Row, language: str = "en") -> dict:
    """What a student sees on the tracking page: no email, no internal notes.
    The history lines are translated into the language of the page (app/i18n.py)."""
    now = db.utcnow()
    events = conn.execute(
        """SELECT message, created_at FROM request_events
           WHERE request_id = ? AND public = 1 ORDER BY created_at, id""", (row["id"],)).fetchall()
    resolved = row["status"] == "Resolved"
    return {
        "trackingCode": row["tracking_code"],
        "name": row["name"],
        "subject": title_of(row),
        "problem": row["problem"],
        "details": row["details"],
        "status": row["status"],
        "category": row["category"],
        "department": row["department"],
        "departmentLabel": routing.label(row["department"]),
        "priority": row["priority"],
        "needsReview": bool(row["needs_review"]),
        "unclear": bool(row["unclear"]),          # the desk could not understand the description yet
        "workflow": row["workflow"],
        "workflowLabel": config.WORKFLOWS[row["workflow"]]["label"],
        "slaHours": config.SLA_HOURS[row["priority"]],
        "fileLimitMb": config.ATTACHMENT_MAX_MB,       # files in the conversation (app/attachments.py)
        # the days the deadline clock stops (app/workflow.py), said next to the deadline
        "daysOff": [day for day in range(7) if day not in config.WORKING_DAYS],
        "workHours": [config.whole(hour) for hour in config.WORK_HOURS],
        "holidays": bool(config.HOLIDAYS),
        "createdAt": row["created_at"],
        "dueAt": row["due_at"],
        "resolvedAt": row["resolved_at"],
        "waitingForStudent": row["status"] == config.WAITING,
        "messages": list_messages(conn, row, for_student=True, language=language),
        "rating": row["rating"],
        "canReply": not resolved,
        "canRate": resolved and row["rating"] is None and not row["anonymised_at"],
        "canReopen": can_reopen(row, now),
        "reopenWindowDays": config.REOPEN_WINDOW_DAYS,
        "events": [{"message": i18n.translate(e["message"], language), "at": e["created_at"]} for e in events],
    }
