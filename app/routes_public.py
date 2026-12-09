"""Pages a student uses: an account, sending a request, "My requests", tracking, FAQ."""

import sqlite3

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from app import attachments, config, confirmations, db, faq, google_auth, i18n, routing, services, students
from app.ai import quality
from app.schemas import (EmailIn, FaqFeedbackIn, FaqSearchIn, LoginIn, MessageIn, PasswordIn, RatingIn, RequestIn,
                         ResetTokenIn, StudentRegisterIn)
from app.security import (DUMMY_HASH, rate_limit, too_many_wrong_codes, too_many_wrong_passwords, verify_password,
                          wrong_code, wrong_password)

router = APIRouter(prefix="/api")


@router.get("/config")
def get_config(conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """Settings the pages need: text limits, privacy facts, demo accounts for the login page."""
    result = {
        "demoMode": config.DEMO_MODE,
        "limits": {"nameMax": config.NAME_MAX, "problemMin": config.PROBLEM_MIN,
                   "problemMax": config.PROBLEM_MAX, "messageMax": config.MESSAGE_MAX,
                   "subjectMax": config.SUBJECT_MAX, "detailsMax": config.DETAILS_MAX,
                   "passwordMin": config.PASSWORD_MIN, "suggestMinChars": config.FAQ_SUGGEST_MIN_CHARS},
        "emailDomains": config.ALLOWED_EMAIL_DOMAINS,      # students register with these addresses
        "resetMinutes": config.PASSWORD_RESET_MINUTES,     # how long a link for a forgotten password works
        "googleSignIn": google_auth.enabled(),             # the button "Sign in with Google" (app/google_auth.py)
        # the home page tells how soon the answer comes and who answers
        "slaHours": config.SLA_HOURS,
        # the days the deadline clock stops (0 = Monday): "Not counted: Saturday, Sunday"
        "daysOff": [day for day in range(7) if day not in config.WORKING_DAYS],
        "workHours": [config.whole(hour) for hour in config.WORK_HOURS],
        "holidays": bool(config.HOLIDAYS),
        # the example on the home page names the department as the admin called it
        "departmentLabels": {name: routing.label(name) for name in config.DEPARTMENTS},
        "fileLimitMb": config.ATTACHMENT_MAX_MB,           # files under the request form (app/attachments.py)
        # shown on the privacy page so that it always matches the real settings
        "privacy": {"retentionDays": config.RETENTION_DAYS, "llmEnabled": bool(config.OPENAI_API_KEY),
                    "emailEnabled": config.EMAIL_ENABLED, "googleEnabled": google_auth.enabled(),
                    "contact": services.department_email(conn, config.ADMIN_NAME)},
    }
    if config.DEMO_MODE:
        # Only for demos: the well-known passwords of the demo people. An account whose
        # password was changed is not a demo account any more and is not listed.
        still_demo = {row["email"] for row in conn.execute("SELECT email FROM staff WHERE is_demo = 1 AND active = 1")}
        result["demoAccounts"] = [
            {"name": name, "email": email, "password": password,
             "department": routing.label(department) if department else "Admin"}
            for name, email, department, password in config.DEMO_STAFF if email in still_demo
        ]
        demo_students = {row["email"] for row in conn.execute(
            "SELECT email FROM students WHERE is_demo = 1 AND active = 1")}
        result["demoStudents"] = [{"name": name, "email": email, "password": password}
                                  for name, email, password in config.DEMO_STUDENTS if email in demo_students]
    return result


# ------------------------------------------------------------- student account
@router.post("/student/register", dependencies=[Depends(rate_limit("register"))])
def register(payload: StudentRegisterIn, request: Request, conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """A new student account. While the email check is on (app/confirmations.py) the answer is
    always "check your email", also for a taken email; demoLink only in a demo without email.
    Without the check the student is signed in at once."""
    language = i18n.language_of(request)
    if confirmations.required():
        link = confirmations.register(conn, name=payload.name, email=payload.email, password=payload.password,
                                      language=language)
        return {"success": True, "checkEmail": True, "email": payload.email,
                "hours": config.CONFIRMATION_HOURS, "demoLink": link}
    try:
        row = students.register(conn, name=payload.name, email=payload.email, password=payload.password)
    except ValueError as problem:
        raise HTTPException(status_code=400, detail=str(problem))
    students.sign_in(request, conn, row)
    return {"success": True, **students.as_student(row)}


@router.post("/student/confirm", dependencies=[Depends(too_many_wrong_passwords)])
def confirm_email(payload: ResetTokenIn, request: Request, conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """The link from the confirmation letter: the account starts working and is signed in."""
    try:
        row = confirmations.confirm(conn, payload.token)
    except ValueError as problem:
        wrong_password(request)          # guessing links counts like guessing passwords
        raise HTTPException(status_code=400, detail=str(problem))
    students.sign_in(request, conn, row)
    return {"success": True, **students.as_student(row)}


@router.post("/student/confirm/resend", dependencies=[Depends(rate_limit("forgot"))])
def resend_confirmation(payload: EmailIn, request: Request, conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """"Send the link again". The answer never says whether the email has an account."""
    link = confirmations.resend(conn, payload.email, i18n.language_of(request))
    return {"success": True, "hours": config.CONFIRMATION_HOURS, "demoLink": link}


@router.post("/student/login", dependencies=[Depends(too_many_wrong_passwords)])
def student_login(payload: LoginIn, request: Request, conn: sqlite3.Connection = Depends(db.get_db)):
    row = students.find_by_email(conn, payload.email)
    # the same time and the same answer for an unknown email and for a wrong password
    valid = verify_password(payload.password, row["password_hash"] if row else DUMMY_HASH)
    if row is None or not valid or not students.can_sign_in(row):
        wrong_password(request)
        raise HTTPException(status_code=401, detail="Incorrect email or password.")
    if confirmations.required() and not confirmations.confirmed(row):
        # only somebody who knows the password learns that the address waits for its link
        return JSONResponse({"error": i18n.tr(i18n.language_of(request), "Please confirm your email first: open "
                                              "the link in the letter we sent to {email}.", email=row["email"]),
                             "code": "email_not_confirmed"}, status_code=403)
    students.sign_in(request, conn, row)
    return {"success": True, **students.as_student(row)}


@router.post("/student/logout")
def student_logout(request: Request) -> dict:
    request.session.pop("student", None)
    return {"success": True}


@router.get("/student/me")
def student_me(student: dict | None = Depends(students.current_student),
               conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """Who is signed in, and how many requests have a new answer: "My requests (1)" in the menu."""
    if student is None:
        return {"loggedIn": False}
    return {"loggedIn": True, **student, "unreadAnswers": len(students.unread_requests(conn, student["id"]))}


@router.post("/student/password", dependencies=[Depends(too_many_wrong_passwords)])
def change_student_password(payload: PasswordIn, request: Request,
                            student: dict = Depends(students.signed_in_student),
                            conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """A student replaces the own password (required after a temporary one)."""
    row = students.get(conn, student["id"])
    if not verify_password(payload.current, row["password_hash"]):
        wrong_password(request)
        raise HTTPException(status_code=400, detail="The current password is not correct.")
    if payload.new == payload.current:
        raise HTTPException(status_code=400, detail="The new password must differ from the current one.")
    key = students.set_password(conn, student["id"], payload.new)
    # this browser stays signed in; every other one has to sign in again
    request.session["student"] = {"id": student["id"], "key": key}
    return {"success": True}


@router.get("/student/requests")
def my_requests(student: dict = Depends(students.require_student),
                conn: sqlite3.Connection = Depends(db.get_db)) -> list[dict]:
    """The requests of the signed-in student: ID, subject, status."""
    return students.request_list(conn, student["id"])


@router.post("/requests", dependencies=[Depends(rate_limit("submit"))])
def submit_request(payload: RequestIn, background: BackgroundTasks, request: Request,
                   student: dict = Depends(students.require_student),
                   conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """A signed-in student sends a request. Name, email and consent come from the account.
    The answer comes back at once; the optional LLM step and the emails run in the background.

    A description that does not look like real words (app/ai/quality.py) comes back with
    code "unclear_text", so the student can rewrite it. Sent again with sendUnclear, it takes
    the "unclear" path: the student is asked to explain, no department gets it meanwhile."""
    language = i18n.language_of(request)
    unclear = quality.looks_unclear(payload.problem)
    if unclear and not payload.sendUnclear:
        return JSONResponse({"error": i18n.tr(language, config.UNCLEAR_TEXT_ERROR), "field": "problem",
                             "code": "unclear_text"}, status_code=400)
    account = students.get(conn, student["id"])
    row = services.create_request(conn, account["name"], account["email"], payload.problem,
                                  subject=payload.subject, details=payload.details,
                                  student_id=account["id"], consent_at=account["consent_at"],
                                  unclear=unclear, ui_language=language)
    background.add_task(services.process_new_request, row["id"])
    return {"success": True, **services.public_view(conn, row, language)}


def find_by_code(conn: sqlite3.Connection, code: str, student: dict | None) -> sqlite3.Row:
    """A request of a student opens only for that student. A request sent before student
    accounts existed has no owner: its tracking code alone opens it."""
    row = conn.execute("SELECT * FROM requests WHERE tracking_code = ?",
                       (code.strip().upper(),)).fetchone()
    if row is not None and row["student_id"] is not None:
        if student is None:
            raise HTTPException(status_code=401, detail="Please sign in to see this request.")
        if student["mustChangePassword"]:
            raise HTTPException(status_code=403, detail="Please choose your own password first.")
        if student["id"] != row["student_id"]:
            row = None          # the same answer as for a code that does not exist
    if row is None:
        raise HTTPException(status_code=404, detail="We could not find a request with this code.")
    return row


@router.get("/track/{code}", dependencies=[Depends(too_many_wrong_codes)])
def track_request(code: str, request: Request, student: dict | None = Depends(students.current_student),
                  conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    try:
        row = find_by_code(conn, code, student)
    except HTTPException:
        wrong_code(request)            # only a code that opened nothing counts as guessing
        raise
    if student is not None and row["student_id"] == student["id"]:
        students.mark_seen(conn, row["id"])          # the answers on this page are not new any more
    return services.public_view(conn, row, i18n.language_of(request))


@router.post("/track/{code}/messages", dependencies=[Depends(rate_limit("reply"))])
def student_message(code: str, payload: MessageIn, background: BackgroundTasks, request: Request,
                    student: dict | None = Depends(students.current_student),
                    conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """The student writes in the conversation."""
    row = find_by_code(conn, code, student)
    try:
        row, notices = services.student_reply(conn, row, payload.body)
    except ValueError as problem:
        raise HTTPException(status_code=400, detail=str(problem))
    background.add_task(services.notify_after_update, row["id"], notices)
    return services.public_view(conn, row, i18n.language_of(request))


@router.post("/track/{code}/files", dependencies=[Depends(rate_limit("reply"))])
def student_file(code: str, background: BackgroundTasks, request: Request, quiet: bool = False,
                 upload: tuple[str, bytes] = Depends(attachments.read_upload),
                 student: dict | None = Depends(students.current_student),
                 conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """The student attaches a screenshot or a document (app/attachments.py).
    quiet=1 when the same answer already had a text or more files: the department gets one
    email for it, not one per file."""
    row = find_by_code(conn, code, student)
    try:
        row, notices = services.attach_file(conn, row, "student", *upload)
    except ValueError as problem:
        raise HTTPException(status_code=400, detail=str(problem))
    if not quiet:
        background.add_task(services.notify_after_update, row["id"], notices)
    return services.public_view(conn, row, i18n.language_of(request))


@router.get("/track/{code}/files/{message_id}")
def student_file_download(code: str, message_id: int, student: dict | None = Depends(students.current_student),
                          conn: sqlite3.Connection = Depends(db.get_db)):
    """A file of the conversation opens only for the student of the request, signed in."""
    row = find_by_code(conn, code, student)
    return attachments.download(conn, row["id"], message_id, for_student=True)


@router.post("/track/{code}/rating", dependencies=[Depends(rate_limit("reply"))])
def rate(code: str, payload: RatingIn, request: Request, student: dict | None = Depends(students.current_student),
         conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """The student rates the answer after the request is resolved."""
    row = find_by_code(conn, code, student)
    try:
        row = services.rate_request(conn, row, payload.rating, payload.comment)
    except ValueError as problem:
        raise HTTPException(status_code=400, detail=str(problem))
    return services.public_view(conn, row, i18n.language_of(request))


@router.post("/track/{code}/reopen", dependencies=[Depends(rate_limit("reply"))])
def reopen(code: str, payload: MessageIn, background: BackgroundTasks, request: Request,
           student: dict | None = Depends(students.current_student),
           conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """The student says the problem is not solved."""
    row = find_by_code(conn, code, student)
    try:
        row, notices = services.reopen_request(conn, row, payload.body)
    except ValueError as problem:
        raise HTTPException(status_code=400, detail=str(problem))
    background.add_task(services.notify_after_update, row["id"], notices)
    return services.public_view(conn, row, i18n.language_of(request))


# ------------------------------------------------------------------------- FAQ
def find_article(conn: sqlite3.Connection, article_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM faq_articles WHERE id = ? AND published = 1", (article_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="This answer does not exist any more.")
    return row


@router.get("/faq")
def list_faq(conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """Every published answer, for the FAQ page and for the ready answers of staff, and the
    most read answers of every language for the home page."""
    rows = faq.list_published(conn)
    return {
        "articles": [faq.article_view(row) for row in rows],
        "popular": {language: [row["id"] for row in sorted(rows, key=lambda row: -row["views"])
                               if row["language"] == language][:6]
                    for language in config.LANGUAGES},
        "categories": config.CATEGORIES,
        "categoryLabels": {category: routing.label(routing.route(category, False))
                           for category in config.CATEGORIES},
        "languages": config.LANGUAGES,
        "minChars": config.FAQ_SUGGEST_MIN_CHARS,
    }


@router.post("/faq/suggest", dependencies=[Depends(rate_limit("suggest"))])
def suggest_faq(payload: FaqSearchIn, conn: sqlite3.Connection = Depends(db.get_db)) -> list[dict]:
    """Answers similar to what the student is typing. The text is compared and forgotten."""
    return faq.search(conn, payload.text, limit=payload.limit)


@router.post("/faq/{article_id}/view", dependencies=[Depends(rate_limit("suggest"))])
def view_faq(article_id: int, conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    faq.record_view(conn, find_article(conn, article_id)["id"])
    return {"success": True}


@router.post("/faq/{article_id}/feedback", dependencies=[Depends(rate_limit("reply"))])
def rate_faq(article_id: int, payload: FaqFeedbackIn, conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """ "This helped" or "this did not help". Pressed under the request form, "helped"
    also means that one request did not have to be sent."""
    faq.record_feedback(conn, find_article(conn, article_id), payload.helpful, payload.source == "form")
    return {"success": True}
