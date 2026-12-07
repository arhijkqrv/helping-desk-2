"""The end-to-end check of the whole system (Sprint 7, scenarios US7-1, US7-2 and US7-3).

The System check page starts it (app/routes_check.py). Six requests in three languages, one of
them with a manual check, go through every stage: sending, the AI, routing, tracking, the
conversation, solving and feedback, analytics. After every stage the check compares what the
student and the department see with what they should see. It uses the functions of the real
pages, but works in an empty database in the memory of the computer (db.in_memory), so the
requests of the site do not change and no email is sent.

A training defect shows that the check really finds mistakes (US7-2). Nothing in the code of the
site is changed: right after one stage the defect spoils its result in the temporary database,
the way a mistake in the code would. The same check without the defect is the check
after the fix (US7-3): what failed has to pass, and what passed has to pass still.
"""

import logging
import re
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta

from app import accounts, analytics, attachments, config, db, desk_queue, routing, services, students, workflow
from app.ai import classifier
from app.examples import EXAMPLES

log = logging.getLogger("helpdesk.check")

STAGES = ("sending", "reading", "routing", "tracking", "conversation", "feedback", "analytics")
STUDENT = ("Test Student", "student@check.example.com")
NOTE = "An internal note"
QUESTION = "Since when do you have this problem?"
ANSWER = "Since this morning."
PICTURE = b"\x89PNG\r\n\x1a\n" + b"the picture of the check"
RATING = 5


@dataclass(frozen=True)
class Case:
    language: str
    subject: str
    problem: str
    category: str        # the right topic


# The four examples of the page and two more, so that every department with a topic of its own is checked.
CASES = {
    **{key: Case(example.language, example.subject, example.problem, example.category)
       for key, example in EXAMPLES.items()},
    "exam": Case("kk", "Емтиханды қайта тапсыру",
                 "Математикадан емтиханды қайта тапсырғым келеді, қалай жазыламын?", "Academic"),
    "card": Case("en", "Lost student ID", "I lost my student ID card, how do I get a new one?", "Student Affairs"),
}


# -------------------------------------------------------------- training defects
def wrong_department(conn: sqlite3.Connection, row: sqlite3.Row) -> None:
    if row["category"] == "Finance":
        other = next(name for name in config.DEPARTMENTS if name != row["department"])
        conn.execute("UPDATE requests SET department = ? WHERE id = ?", (other, row["id"]))


def open_note(conn: sqlite3.Connection, row: sqlite3.Row) -> None:
    conn.execute("UPDATE messages SET internal = 0 WHERE request_id = ?", (row["id"],))


def clock_goes_on(conn: sqlite3.Connection, row: sqlite3.Row) -> None:
    conn.execute("UPDATE requests SET waiting_since = NULL WHERE id = ?", (row["id"],))


def lost_answer(conn: sqlite3.Connection, row: sqlite3.Row) -> None:
    conn.execute("DELETE FROM messages WHERE request_id = ? AND body = ?", (row["id"], ANSWER))


def new_id(conn: sqlite3.Connection, row: sqlite3.Row) -> None:
    conn.execute("UPDATE requests SET tracking_code = ? WHERE id = ?", (services.new_tracking_code(conn), row["id"]))


@dataclass(frozen=True)
class Defect:
    after: str               # the moment it strikes: right after this action
    spoil: Callable[[sqlite3.Connection, sqlite3.Row], None]
    severity: str            # as in docs/defect-log.md: P0 critical ... P3 low


DEFECTS = {
    "department": Defect("sent", wrong_department, "P1"),
    "note": Defect("asked", open_note, "P0"),
    "clock": Defect("asked", clock_goes_on, "P2"),
    "answer": Defect("answered", lost_answer, "P1"),
    "id": Defect("reopened", new_id, "P1"),
}


# ---------------------------------------------------------------------- the check
class Report:
    """The results: one line for every comparison."""

    def __init__(self) -> None:
        self.lines: list[dict] = []

    def compare(self, stage: str, about: str | None, check: str, expected, actual) -> None:
        """`about` = the request (a key of CASES) or, for the analytics, the department."""
        self.lines.append({"stage": stage, "about": about, "check": check, "expected": expected,
                           "actual": actual, "ok": expected == actual})


def working_morning() -> datetime:
    """An hour after the start of the next working day: the hours the check plays through are
    all working time, so the deadline clock can be checked on any day of the week."""
    today = db.utcnow().astimezone(workflow.local_zone()).date()
    for day in (today + timedelta(days=number) for number in range(1, 400)):
        window = workflow.working_window(day)
        if window:
            return window[0] + timedelta(hours=1)
    return db.utcnow()           # no working days in the settings: every hour counts


def add_people(conn: sqlite3.Connection) -> tuple[int, dict[str, dict]]:
    """A student and one person in every department, with passwords nobody can use."""
    now = db.to_iso(db.utcnow())
    student_id = conn.execute(
        """INSERT INTO students (email, name, password_hash, session_key, consent_at, created_at)
           VALUES (?, ?, '-', '-', ?, ?)""", (STUDENT[1], STUDENT[0], now, now)).lastrowid
    for number, department in enumerate(config.DEPARTMENTS, start=1):
        conn.execute("""INSERT INTO staff (email, name, department, password_hash, session_key, created_at)
                        VALUES (?, ?, ?, '-', '-', ?)""",
                     (f"person{number}@check.example.com", f"Test Person {number}", department, now))
    conn.commit()
    return student_id, {person["department"]: person for person in accounts.list_all(conn)}


def check_request(conn: sqlite3.Connection, report: Report, name: str, student_id: int, people: dict,
                  start: datetime, strike: Callable[[str, int], sqlite3.Row]) -> str:
    """One request from the form to the rating. Returns the department that has to solve it.
    strike(action, id) reads the request again after an action, spoiled by the training defect
    when this is its moment."""
    case = CASES[name]

    def compare(stage: str, check: str, expected, actual) -> None:
        report.compare(stage, name, check, expected, actual)

    def at(minutes: int) -> datetime:
        return start + timedelta(minutes=minutes)

    def page() -> dict:
        """What the student sees by the ID; nothing when the ID does not work any more."""
        found = conn.execute("SELECT * FROM requests WHERE tracking_code = ?", (code,)).fetchone()
        return services.public_view(conn, found) if found else {}

    def card(department: str) -> dict:
        """What the department finds in its queue by the ID."""
        found = desk_queue.build(conn, as_desk(people[department]), search=code)["requests"]
        return found[0] if found else {}

    # 1. The student sends the form and gets the ID.
    row = services.create_request(conn, *STUDENT, case.problem, subject=case.subject, student_id=student_id,
                                  now=start, is_demo=True, consent=True, ui_language=case.language)
    code = row["tracking_code"]
    row = strike("sent", row["id"])
    compare("sending", "id_given", True, bool(re.fullmatch(r"HD-[A-Z2-9]{5}-[A-Z2-9]{5}", code)))
    compare("sending", "subject_kept", case.subject, page().get("subject"))
    compare("sending", "text_kept", case.problem, page().get("problem"))
    compare("sending", "status_new", "New", page().get("status"))

    # 2. The AI reads it. Below the threshold it does not choose the department.
    sure = row["ai_confidence"] >= classifier.threshold()
    compare("reading", "language", case.language, row["language"])
    if sure:
        compare("reading", "category", case.category, row["ai_category"])
    compare("reading", "manual_check", not sure, bool(row["ai_needs_review"]))

    # 3. The department of the rules gets it and nobody else. When the AI was not sure, a
    #    person of the manual check sends the request on.
    if not sure:
        desk = routing.triage_department()
        compare("routing", "to_manual_check", desk, row["department"])
        row, _ = services.update_request(conn, row, people[desk]["name"], now=at(5), staff_id=people[desk]["id"],
                                         department=routing.route(case.category, False))
    right = routing.route(case.category, False)
    compare("routing", "department", right, row["department"])
    compare("routing", "in_queue", True, bool(card(right)))
    compare("routing", "only_there", 0, sum(bool(card(other)) for other in people if other != right))

    # 4. The department takes it; both sides follow the same request.
    desk = people[row["department"]]
    row, _ = services.assign_request(conn, row, desk["name"], desk, by_id=desk["id"], now=at(10))
    row, _ = services.update_request(conn, row, desk["name"], status="In Progress", now=at(10), staff_id=desk["id"])
    mine = [line for line in students.request_list(conn, student_id) if line["trackingCode"] == code]
    compare("tracking", "status_student", "In Progress", page().get("status"))
    compare("tracking", "my_requests", 1, len(mine))
    compare("tracking", "id_student", code, page().get("trackingCode"))
    compare("tracking", "id_desk", code, card(row["department"]).get("trackingCode"))
    compare("tracking", "same_deadline", page().get("dueAt"), card(row["department"]).get("dueAt"))

    # 5. A question with an internal note, half an hour later the answer with a picture.
    row, _ = services.staff_reply(conn, row, desk["name"], NOTE, internal=True, now=at(20), staff_id=desk["id"])
    row, _ = services.staff_reply(conn, row, desk["name"], QUESTION, then="wait", now=at(20), staff_id=desk["id"])
    row = strike("asked", row["id"])
    seen = [message["body"] for message in page().get("messages", [])]
    compare("conversation", "waiting", config.WAITING, page().get("status"))
    compare("conversation", "question", True, QUESTION in seen)
    compare("conversation", "note_hidden", False, NOTE in seen)
    row, _ = services.student_reply(conn, row, ANSWER, now=at(50))
    row, _ = services.attach_file(conn, row, "student", "picture.png", PICTURE, now=at(51))
    row = strike("answered", row["id"])
    messages = services.list_messages(conn, row, for_student=False)
    compare("conversation", "answer", True, any(message["body"] == ANSWER for message in messages))
    compare("conversation", "file", True, any("file" in message for message in messages))
    compare("conversation", "working_again", "In Progress", page().get("status"))
    waited = workflow.working_seconds_between(at(20), at(50))
    compare("conversation", "clock_stopped", db.to_iso(workflow.due_at(start, row["priority"], waited)),
            page().get("dueAt"))

    # 6. Solved, reopened, solved again and rated: still the same request.
    row, _ = services.staff_reply(conn, row, desk["name"], "Done.", then="resolve", now=at(60), staff_id=desk["id"])
    compare("feedback", "solved", "Resolved", page().get("status"))
    row, _ = services.reopen_request(conn, row, "It is not solved.", now=at(70))
    row = strike("reopened", row["id"])
    compare("feedback", "id_after_reopening", code, row["tracking_code"])
    compare("feedback", "reopened", "In Progress", card(row["department"]).get("status"))
    row, _ = services.staff_reply(conn, row, desk["name"], "Now it is.", then="resolve", now=at(80),
                                  staff_id=desk["id"])
    compare("feedback", "solved_again", "Resolved", page().get("status"))
    row = services.rate_request(conn, row, RATING, "Thank you!", now=at(90))
    compare("feedback", "rating", RATING, card(row["department"]).get("rating"))
    return right


def as_desk(person: sqlite3.Row) -> dict:
    return {"id": person["id"], "isAdmin": False, "department": person["department"]}


def run(defect: str | None = None) -> dict:
    """The whole check, with the training defect when one is given. A step that stops with an
    error is a failed check too, and the other requests are still checked."""
    report, responsible = Report(), []
    planted = DEFECTS[defect] if defect else None
    start = working_morning()
    with closing(db.in_memory()) as conn:

        def strike(action: str, request_id: int) -> sqlite3.Row:
            if planted and planted.after == action:
                planted.spoil(conn, services.get_request(conn, request_id))
                conn.commit()
            return services.get_request(conn, request_id)

        try:
            student_id, people = add_people(conn)
            for name in CASES:
                checks_before = len(report.lines)
                try:
                    responsible.append(check_request(conn, report, name, student_id, people, start, strike))
                except Exception as error:
                    log.exception("The system check stopped at the request %s", name)
                    stage = report.lines[-1]["stage"] if len(report.lines) > checks_before else STAGES[0]
                    report.compare(stage, name, "no_error", "", f"{type(error).__name__}: {error}")

            # 7. The analytics count every request once, in its department.
            numbers = analytics.build(conn, 1, None, now=start + timedelta(hours=2))
            counted = {line["label"]: line["count"] for line in numbers["byDepartment"]}
            for department in config.DEPARTMENTS:
                report.compare("analytics", department, "counted", responsible.count(department),
                               counted[department])
            report.compare("analytics", None, "ratings", len(CASES), numbers["satisfaction"]["ratings"])
        finally:
            for message in conn.execute("SELECT file_stored FROM messages WHERE file_stored IS NOT NULL").fetchall():
                attachments.remove(message["file_stored"])       # the only thing the check writes to the disk

    failed = [line for line in report.lines if not line["ok"]]
    return {
        "defect": defect,
        "severity": planted.severity if planted else None,
        "requests": len(CASES),
        "total": len(report.lines),
        "failed": [{**line, "subject": CASES[line["about"]].subject if line["about"] in CASES else None}
                   for line in failed],
        "stages": [{"key": stage,
                    "total": sum(line["stage"] == stage for line in report.lines),
                    "passed": sum(line["stage"] == stage and line["ok"] for line in report.lines)}
                   for stage in STAGES],
        # every check with its result: the page compares the run after the fix with the one before
        "results": {f"{line['about']}:{line['stage']}:{line['check']}": line["ok"] for line in report.lines},
    }


# --------------------------------------------------------------- the real defects
DEFECT_LOG = config.BASE_DIR / "docs" / "defect-log.md"


def real_defects() -> dict | None:
    """How many real defects the team has recorded and fixed: the rows of the summary
    table in docs/defect-log.md. None when the file is not there."""
    if not DEFECT_LOG.is_file():
        return None
    rows = re.findall(r"^\| D-\d+ \|.*$", DEFECT_LOG.read_text(encoding="utf-8"), flags=re.MULTILINE)
    return {"found": len(rows), "fixed": sum("| Fixed" in row for row in rows)} if rows else None
