"""Sign-in and accounts: log in and out, change the own password, a forgotten password,
manage the accounts of staff and students (admins)."""

import hmac
import secrets
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse

from app import accounts, config, confirmations, db, google_auth, i18n, passwords, routing, students
from app.ai import llm
from app.google_auth import GoogleError
from app.schemas import (AccountIn, AccountPatch, ForgotPasswordIn, GoogleRegisterIn, LoginIn, PasswordIn,
                         ResetPasswordIn, ResetTokenIn, StudentPatch)
from app.security import DUMMY_HASH, rate_limit, too_many_wrong_passwords, verify_password, wrong_password

router = APIRouter(prefix="/api")


def department_names() -> dict:
    names = list(config.DEPARTMENTS)
    return {"departments": names,
            "departmentLabels": {name: routing.label(name) for name in names}}


# --------------------------------------------------------------------- sign-in
@router.post("/auth/login", dependencies=[Depends(too_many_wrong_passwords)])
def login(payload: LoginIn, request: Request, conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    row = accounts.find_by_email(conn, payload.email)
    # Check a dummy hash for unknown logins so that both cases take the same time.
    valid = verify_password(payload.password, row["password_hash"] if row else DUMMY_HASH)
    # One answer for every reason, so nobody can find out which emails have an account.
    if row is None or not valid or not accounts.can_sign_in(row):
        wrong_password(request)
        raise HTTPException(status_code=401, detail="Incorrect email or password.")
    accounts.sign_in(request, conn, row)
    return {"success": True, **accounts.as_staff(row)}


@router.post("/auth/logout")
def logout(request: Request) -> dict:
    request.session.pop("staff", None)
    return {"success": True}


@router.get("/auth/me")
def me(staff: dict | None = Depends(accounts.current_staff)) -> dict:
    """Who is signed in, plus the lists every staff page needs."""
    person = staff or {}
    return {
        "loggedIn": bool(staff),
        "id": person.get("id"),
        "name": person.get("name"),
        "email": person.get("email"),
        "department": person.get("department"),
        "isAdmin": bool(person.get("isAdmin")),
        "mustChangePassword": bool(person.get("mustChangePassword")),
        **department_names(),
        "priorities": config.PRIORITIES,
        "statuses": config.STATUSES,
        "waitingStatus": config.WAITING,
        "languages": config.LANGUAGES,
        "slaHours": config.SLA_HOURS,
        "workHours": [config.whole(hour) for hour in config.WORK_HOURS],
        "fileLimitMb": config.ATTACHMENT_MAX_MB,         # files in the conversation (app/attachments.py)
        "autoCloseHours": config.AUTO_CLOSE_AFTER_HOURS,
        "passwordMin": config.PASSWORD_MIN,
        "emailEnabled": config.EMAIL_ENABLED,
        "llmEnabled": llm.enabled(),
        "demoMode": config.DEMO_MODE,                    # the admin's menu has "System check" (app/routes_check.py)
    }


@router.post("/auth/password", dependencies=[Depends(too_many_wrong_passwords)])
def change_password(payload: PasswordIn, request: Request, staff: dict = Depends(accounts.signed_in),
                    conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """A person replaces their own password (required after a temporary one)."""
    row = accounts.get(conn, staff["id"])
    if not verify_password(payload.current, row["password_hash"]):
        wrong_password(request)
        raise HTTPException(status_code=400, detail="The current password is not correct.")
    if payload.new == payload.current:
        raise HTTPException(status_code=400, detail="The new password must differ from the current one.")
    key = accounts.set_password(conn, staff["id"], payload.new, temporary=False)
    # this browser stays signed in; every other one has to sign in again
    request.session["staff"] = {"id": staff["id"], "key": key}
    return {"success": True}


# ------------------------------------------------------- sign in with Google
def page_of_site(value: str) -> str:
    """Where to go after signing in: only a page of this site, never another website."""
    return value if value.startswith("/") and not value.startswith("//") else "/"


def go(page: str) -> RedirectResponse:
    return RedirectResponse(page, status_code=303)


@router.get("/auth/google/start")
def google_start(request: Request, account: str = Query("student", alias="for"), next: str = "/") -> RedirectResponse:
    """The button "Sign in with Google" leads here; the browser goes on to Google (app/google_auth.py)."""
    if not google_auth.enabled():
        raise HTTPException(status_code=404, detail="Sign in with Google is not set up.")
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    request.session["google"] = {"state": state, "nonce": nonce, "next": page_of_site(next),
                                 "account": "staff" if account == "staff" else "student"}
    return go(google_auth.sign_in_url(state, nonce))


@router.get("/auth/google/callback")
def google_callback(request: Request, code: str = "", state: str = "", error: str = "",
                    conn: sqlite3.Connection = Depends(db.get_db)) -> RedirectResponse:
    """Google sends the browser back here. A problem goes back to the sign-in page as ?google=<what>."""
    started = request.session.pop("google", None) or {}
    staff = started.get("account") == "staff"
    sign_in_page = "/department-login.html" if staff else "/student-login.html"
    try:
        if error:                                  # the person pressed "Cancel" at Google
            raise GoogleError("cancelled")
        if not started or not hmac.compare_digest(state.encode(), started["state"].encode()):
            raise GoogleError("failed")            # not started in this browser, or too long ago
        person = google_auth.identity(google_auth.exchange_code(code), started["nonce"])
    except GoogleError as problem:
        return go(f"{sign_in_page}?google={problem.code}")

    if staff:                                      # staff accounts are made by the admin only
        row = accounts.find_by_email(conn, person["email"])
        if row is None or not accounts.can_sign_in(row):
            return go(f"{sign_in_page}?google=no_account")
        accounts.sign_in(request, conn, row)
        return go("/account.html" if row["must_change_password"] else "/dashboard.html")

    row = students.find_by_email(conn, person["email"])
    if row is None:      # a new student checks the name and agrees to the data processing first
        request.session["google_student"] = {**person, "next": started["next"]}
        return go(f"{sign_in_page}?mode=google")
    if not students.can_sign_in(row):
        return go(f"{sign_in_page}?google=no_account")
    if not confirmations.confirmed(row):          # Google has checked the address (app/confirmations.py)
        row = confirmations.confirm_with_google(conn, row)
    students.sign_in(request, conn, row)
    return go("/student-account.html" if row["must_change_password"] else started["next"])


@router.get("/auth/google/pending")
def google_pending(request: Request) -> dict:
    """A new student back from Google: the email and the name to check."""
    pending = request.session.get("google_student")
    if not pending:
        raise HTTPException(status_code=404, detail="Please sign in with Google again.")
    return {"email": pending["email"], "name": pending["name"]}


@router.post("/auth/google/register", dependencies=[Depends(rate_limit("register"))])
def google_register(payload: GoogleRegisterIn, request: Request,
                    conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """The account of a new student who signed in with Google. It gets a random password that
    nobody knows; the student can set an own one later with "Forgot your password?"."""
    pending = request.session.get("google_student")
    if not pending:
        raise HTTPException(status_code=400, detail="Please sign in with Google again.")
    try:
        row = students.register(conn, name=payload.name, email=pending["email"], password=secrets.token_urlsafe(24))
    except ValueError as problem:
        raise HTTPException(status_code=400, detail=str(problem))
    request.session.pop("google_student", None)
    students.sign_in(request, conn, row)
    return {"success": True, "next": pending["next"], **students.as_student(row)}


# ----------------------------------------------------------- forgotten password
@router.post("/password/forgot", dependencies=[Depends(rate_limit("forgot"))])
def forgot_password(payload: ForgotPasswordIn, request: Request,
                    conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """Send a one-time link to the email (app/passwords.py). The answer never says whether
    the email has an account; demoLink is set only in a demo without email."""
    link = passwords.send_link(conn, payload.account, payload.email, i18n.language_of(request))
    return {"success": True, "minutes": config.PASSWORD_RESET_MINUTES, "demoLink": link}


@router.post("/password/check", dependencies=[Depends(too_many_wrong_passwords)])
def check_reset_link(payload: ResetTokenIn, request: Request, conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """Whose password the link sets, before the new password is typed."""
    try:
        return passwords.check(conn, payload.token)
    except ValueError as problem:
        wrong_password(request)          # guessing links counts like guessing passwords
        raise HTTPException(status_code=400, detail=str(problem))


@router.post("/password/reset", dependencies=[Depends(too_many_wrong_passwords)])
def reset_with_link(payload: ResetPasswordIn, request: Request, conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """Set the new password. The person then signs in with it."""
    try:
        account = passwords.set_new_password(conn, payload.token, payload.password)
    except ValueError as problem:
        wrong_password(request)
        raise HTTPException(status_code=400, detail=str(problem))
    return {"success": True, "account": account}


# -------------------------------------------------------------------- accounts
def load_account(conn: sqlite3.Connection, staff_id: int) -> sqlite3.Row:
    row = accounts.get(conn, staff_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    return row


@router.get("/staff")
def list_accounts(admin: dict = Depends(accounts.require_admin),
                  conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    return {"accounts": [accounts.account_view(row) for row in accounts.list_all(conn)],
            **department_names(), "demoMode": config.DEMO_MODE}


@router.post("/staff")
def create_account(payload: AccountIn, admin: dict = Depends(accounts.require_admin),
                   conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """The answer holds the temporary password. It is shown once and stored only as a hash."""
    try:
        row, password = accounts.create(conn, name=payload.name, email=payload.email,
                                        department=payload.department, is_admin=payload.isAdmin)
    except ValueError as problem:
        raise HTTPException(status_code=400, detail=str(problem))
    return {"account": accounts.account_view(row), "temporaryPassword": password}


@router.patch("/staff/{staff_id}")
def update_account(staff_id: int, payload: AccountPatch, admin: dict = Depends(accounts.require_admin),
                   conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """Rename, move to another department, make an admin, switch off or on."""
    row = load_account(conn, staff_id)
    try:
        updated = accounts.update(conn, row, admin, name=payload.name, department=payload.department,
                                  is_admin=payload.isAdmin, active=payload.active)
    except ValueError as problem:
        raise HTTPException(status_code=400, detail=str(problem))
    return accounts.account_view(updated)


@router.post("/staff/{staff_id}/reset-password")
def reset_password(staff_id: int, admin: dict = Depends(accounts.require_admin),
                   conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """For somebody who forgot the password: a new temporary one, shown once."""
    row = load_account(conn, staff_id)
    if row["id"] == admin["id"]:
        raise HTTPException(status_code=400, detail='Change your own password on the "My account" page.')
    password = accounts.reset_password(conn, row)
    return {"account": accounts.account_view(accounts.get(conn, staff_id)), "temporaryPassword": password}


# ------------------------------------------------------------ student accounts
def load_student(conn: sqlite3.Connection, student_id: int) -> sqlite3.Row:
    row = students.get_with_requests(conn, student_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    return row


@router.get("/students")
def list_students(admin: dict = Depends(accounts.require_admin),
                  conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    return {"students": [students.student_view(row) for row in students.list_all(conn)],
            "demoMode": config.DEMO_MODE}


@router.patch("/students/{student_id}")
def update_student(student_id: int, payload: StudentPatch, admin: dict = Depends(accounts.require_admin),
                   conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """Switch a student account off or on."""
    students.set_active(conn, load_student(conn, student_id), payload.active)
    return students.student_view(load_student(conn, student_id))


@router.post("/students/{student_id}/reset-password")
def reset_student_password(student_id: int, admin: dict = Depends(accounts.require_admin),
                           conn: sqlite3.Connection = Depends(db.get_db)) -> dict:
    """A temporary password for a student who can not use the email link. Shown once."""
    password = students.reset_password(conn, load_student(conn, student_id))
    return {"student": students.student_view(load_student(conn, student_id)), "temporaryPassword": password}
