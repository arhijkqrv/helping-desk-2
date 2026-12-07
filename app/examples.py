"""Step-by-step examples: one request goes through the whole system (Sprint 7, scenario US7-1).

The System check page shows them to the admin of a demo site (app/routes_check.py). "Next step"
makes the next step of the story with the functions of the real pages (app/services.py): the
student sends the request, the AI reads it, the department asks, the student answers, the
department solves the problem, the student reopens the request and rates the answer. It is one
request with one ID all the way, marked as demo data, so it sends no email.

A step can also be made by hand on the real pages. The page works out how far the story is from
the request and its history, not from a counter of its own, so it always shows what really happened.

The column requests.example keeps the key of the example and the ID the student got at the start
("portal HD-7KQ2M-X9PRT"): that copy shows whether the ID is still the same.
"""

import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path

from app import config, db, desk_queue, routing, services
from app.ai import classifier, pipeline

FILES = Path(__file__).resolve().parent / "example_files"
RATING = 5


@dataclass(frozen=True)
class Example:
    student: str             # the email of the demo student who sends it (config.DEMO_STUDENTS)
    language: str
    subject: str
    problem: str
    category: str            # the right topic; its department is on the Routing page
    note: str                # an internal note of the department: the student must not see it
    question: str
    answer: str
    solution: str
    not_solved: str          # why the student reopens the request
    second_solution: str
    comment: str             # next to the rating
    file: tuple[str, str] | None = None        # (file in example_files, the name the student gave it)


# The texts are written in the language of the student, like real requests.
EXAMPLES = {
    "water": Example(
        student="asylzhan@student.example.edu", language="kk", category="Accommodation",
        subject="Ыстық су жоқ",
        problem="Жатақханада ыстық су жоқ, үш күн болды",
        note="Жөндеушілерге хабарлап жатырмын.",
        question="Сәлеметсіз бе! Қай қабатта тұрасыз? Судың суретін де жіберіңізші.",
        answer="Үшінші қабатта тұрамын. Душтағы термометрдің суретін тіркедім.",
        solution="Рақмет! Құбыр жөнделді, ыстық су қосылды.",
        not_solved="Ыстық су бір сағаттан кейін қайта тоқтап қалды.",
        second_solution="Кешірім сұраймыз! Ақау толық жойылды, енді ыстық су тоқтамайды.",
        comment="Рақмет, ыстық су бар!",
        file=("water.png", "душ.png")),
    "scholarship": Example(
        student="polina@student.example.edu", language="ru", category="Finance",
        subject="Стипендия не пришла",
        problem="Не пришла стипендия в этом месяце, хотя у всех уже есть",
        note="Проверяю ведомость за этот месяц.",
        question="Здравствуйте! Пришлите, пожалуйста, снимок экрана с последними поступлениями на карту.",
        answer="Снимок экрана прикреплён: в прошлом месяце стипендия пришла, в этом её нет.",
        solution="Спасибо! Выплата задержалась в банке, мы отправили её ещё раз.",
        not_solved="Деньги пока не пришли, новых поступлений нет.",
        second_solution="Извините за задержку! Банк подтвердил перевод: стипендия уже на карте.",
        comment="Спасибо, стипендия пришла!",
        file=("scholarship.png", "поступления.png")),
    "portal": Example(
        student="david@student.example.edu", language="en", category="IT",
        subject="Portal login",
        problem="I can't log in to the student portal, the password reset link does not work",
        note="Checking the log of the password reset links.",
        question="Hello! What does the page say when you open the link? A screenshot would help.",
        answer="It says that the link is no longer valid. I have attached a screenshot.",
        solution="Thank you! We have sent you a new link. Please open it and choose a new password.",
        not_solved="The new link works, but I still can't log in with the new password.",
        second_solution="Sorry about that! Your account was locked, and we have unlocked it. Please try again.",
        comment="It works now, thank you!",
        file=("portal.png", "screenshot.png")),
    # the AI is not sure about this one: a person at Student Support checks it first
    "rehearsal": Example(
        student="polina@student.example.edu", language="ru", category="Student Affairs",
        subject="Репетиции концерта",
        problem="Нам негде репетировать перед концертом. Кто может помочь?",
        note="Смотрю расписание актового зала.",
        question="Здравствуйте! Сколько вас человек и в какие дни удобно репетировать?",
        answer="Нас восемь, удобно во вторник и в четверг после занятий.",
        solution="Спасибо! Мы забронировали для вас актовый зал на вторник и четверг.",
        not_solved="В четверг зал был занят, репетиция не состоялась.",
        second_solution="Извините за накладку! Теперь зал закреплён за вами на оба дня.",
        comment="Спасибо, репетиции идут!"),
}

# The story. The first three steps happen in the same second, when the student sends the form.
END = ("asked", "answered", "solved", "reopened", "solved_again", "rated")
STEPS = ("sent", "read", "routed", *END)
REVIEW_STEPS = ("sent", "read", "review", "moved", *END)        # when the AI is not sure

_lock = threading.Lock()         # one step at a time: a button pressed twice makes one step


# ------------------------------------------------------------- where the story is
def find(conn: sqlite3.Connection, key: str) -> sqlite3.Row | None:
    """The request of the example, or None before its first step."""
    return conn.execute("SELECT * FROM requests WHERE example LIKE ? ORDER BY id DESC LIMIT 1",
                        (f"{key} %",)).fetchone()


def text_of(example: Example) -> str:
    return f"{example.subject}\n{example.problem}"


def steps_of(example: Example, row: sqlite3.Row | None) -> tuple[str, ...]:
    """The steps of the story: with a manual check when the AI is (or, before the first step,
    would be) not sure about the text."""
    unsure = bool(row["ai_needs_review"]) if row is not None else pipeline.triage(text_of(example)).needs_review
    return REVIEW_STEPS if unsure else STEPS


def facts(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, bool]:
    """Which steps have happened, worked out from the request and its history."""
    asked = answered = False
    for event in conn.execute("SELECT kind, actor, message FROM request_events WHERE request_id = ? ORDER BY id",
                              (row["id"],)):
        if event["kind"] == "status" and event["message"].endswith("is waiting for the student's answer"):
            asked = True
        elif event["kind"] == "reply" and event["actor"] == "Student":
            answered = answered or asked
    reopened, resolved = row["reopened_count"] > 0, row["status"] == "Resolved"
    return {"sent": True, "read": True, "routed": True, "review": True, "moved": not row["needs_review"],
            "asked": asked, "answered": answered, "solved": resolved or reopened, "reopened": reopened,
            "solved_again": resolved and reopened, "rated": row["rating"] is not None}


def progress(conn: sqlite3.Connection, example: Example, row: sqlite3.Row | None) -> tuple[list[dict], int]:
    """The steps with their state, and how many of them are behind. A step that was left out
    by hand (solved without a question) is "skipped" once a later one has happened."""
    steps = steps_of(example, row)
    happened = facts(conn, row) if row is not None else {}
    behind = max((number for number, step in enumerate(steps, start=1) if happened.get(step)), default=0)
    states = ["todo" if number > behind else "done" if happened[step] else "skipped"
              for number, step in enumerate(steps, start=1)]
    return [{"key": step, "state": state} for step, state in zip(steps, states)], behind


# ------------------------------------------------------------------- the next step
def person(conn: sqlite3.Connection, row: sqlite3.Row, admin: dict) -> dict:
    """Who works on the request: its owner, else somebody from its department (demo people
    first), else the admin who presents the example."""
    found = conn.execute("""SELECT id, name FROM staff WHERE active = 1 AND (id = ? OR department = ?)
                            ORDER BY id = ? DESC, is_demo DESC, id LIMIT 1""",
                         (row["assignee_id"], row["department"], row["assignee_id"])).fetchone()
    return dict(found) if found else {"id": admin["id"], "name": admin["name"]}


def send(conn: sqlite3.Connection, key: str, example: Example) -> None:
    """Step 1: the demo student sends the form. The AI reads and routes it at once."""
    student = conn.execute("SELECT * FROM students WHERE email = ? AND active = 1", (example.student,)).fetchone()
    if student is None:
        raise ValueError("The demo student of this example does not exist or is switched off.")
    row = services.create_request(conn, student["name"], student["email"], example.problem,
                                  subject=example.subject, student_id=student["id"],
                                  consent_at=student["consent_at"], is_demo=True, ui_language=example.language)
    conn.execute("UPDATE requests SET example = ? WHERE id = ?", (f"{key} {row['tracking_code']}", row["id"]))
    conn.commit()


def act(conn: sqlite3.Connection, example: Example, row: sqlite3.Row, step: str, admin: dict) -> None:
    """One step of the story, made with the functions of the real pages."""
    desk = person(conn, row, admin)
    by = {"staff_id": desk["id"]}
    if step == "moved":
        services.update_request(conn, row, desk["name"], department=routing.route(example.category, False), **by)
    elif step == "asked":
        row, _ = services.staff_reply(conn, row, desk["name"], example.note, internal=True, **by)
        services.staff_reply(conn, row, desk["name"], example.question, then="wait", **by)
    elif step == "answered":
        row, _ = services.student_reply(conn, row, example.answer)
        if example.file:
            source, name = example.file
            services.attach_file(conn, row, "student", name, (FILES / source).read_bytes())
    elif step in ("solved", "solved_again"):
        text = example.solution if step == "solved" else example.second_solution
        services.staff_reply(conn, row, desk["name"], text, then="resolve", **by)
    elif step == "reopened":
        services.reopen_request(conn, row, example.not_solved)
    elif step == "rated":
        services.rate_request(conn, row, RATING, example.comment)


def next_step(conn: sqlite3.Connection, key: str, behind: int, admin: dict) -> None:
    """Make the next step. `behind` is how many steps the page has seen: when more has happened
    meanwhile (by hand, or a button was pressed twice), nothing is done and the page
    first shows what is new."""
    example = EXAMPLES[key]
    with _lock:
        row = find(conn, key)
        steps, really_behind = progress(conn, example, row)
        if behind != really_behind or really_behind == len(steps):
            return
        if row is None:
            send(conn, key, example)
        else:
            act(conn, example, row, steps[really_behind]["key"], admin)


def start_again(conn: sqlite3.Connection, key: str) -> None:
    """Remove the request of the example (with its files), so the story starts from step 1."""
    with _lock:
        for row in conn.execute("SELECT id FROM requests WHERE example LIKE ?", (f"{key} %",)).fetchall():
            services.delete_request(conn, row["id"])
        conn.commit()


# ----------------------------------------------------------------- what the page shows
def both_sides(conn: sqlite3.Connection, example: Example, row: sqlite3.Row) -> list[dict]:
    """What the student and the department see now, line by line, and whether it is right.

    The department's side comes from the queue where the request should be, searched by the ID
    the student got at the start: a lost request, a wrong department or a changed ID would show."""
    first_code = row["example"].split(" ", 1)[1]
    right = routing.route(example.category, bool(row["needs_review"]))
    page = services.public_view(conn, row)
    cards = desk_queue.build(conn, {"id": 0, "isAdmin": False, "department": right}, search=first_code)["requests"]
    card = next((found for found in cards if found["trackingCode"] == first_code), None) or {}
    notes = card.get("noteCount", 0)
    hidden = not any(message["body"] == example.note for message in page["messages"])
    return [
        {"key": "id", "student": page["trackingCode"], "desk": card.get("trackingCode"),
         "ok": page["trackingCode"] == first_code == card.get("trackingCode")},
        {"key": "subject", "student": page["subject"], "desk": card.get("title"),
         "ok": (page["subject"], page["problem"]) == (example.subject, example.problem)
         == (card.get("title"), card.get("problem"))},
        {"key": "department", "student": page["departmentLabel"], "desk": card.get("departmentLabel"),
         "ok": page["department"] == right == card.get("department")},
        {"key": "status", "student": page["status"], "desk": card.get("status"),
         "ok": page["status"] == card.get("status")},
        {"key": "messages", "student": len(page["messages"]), "desk": card.get("messageCount"), "notes": notes,
         "ok": len(page["messages"]) == card.get("messageCount") and hidden},
    ]


def view(conn: sqlite3.Connection, key: str, language: str) -> dict:
    """An example as the System check page shows it."""
    example, row = EXAMPLES[key], find(conn, key)
    steps, behind = progress(conn, example, row)
    student = conn.execute("SELECT name FROM students WHERE email = ?", (example.student,)).fetchone()
    result = {
        "key": key,
        "language": config.LANGUAGES[example.language],
        "student": student["name"] if student else example.student,
        "subject": example.subject,
        "problem": example.problem,
        "department": routing.label(routing.route(example.category, False)),       # where it has to end up
        "manualCheck": steps[2]["key"] == "review",
        "checkedBy": routing.label(routing.triage_department()),
        "steps": steps,
        "behind": behind,
        "request": None,
    }
    if row is not None:
        names = services.staff_names(conn)
        stats = services.message_stats(conn)
        result["request"] = {
            **services.staff_view(row, db.utcnow(), stats.get(row["id"]), names),
            "threshold": classifier.threshold(),
            "messages": services.list_messages(conn, row, for_student=False, language=language),
            "sides": both_sides(conn, example, row),
        }
    return result
