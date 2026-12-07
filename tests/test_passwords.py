"""Passwords: a forgotten password by an email link (students and staff), a student changes
the own password, an admin looks after student accounts, only university addresses register."""

from contextlib import closing
from datetime import timedelta

from fastapi.testclient import TestClient

from app import config, db, i18n, passwords
from app.main import app
from tests.conftest import STUDENT_PASSWORD, become_student, demo_person

EMAIL = "aida@university.edu"
NEW_PASSWORD = "a brand new passphrase"


def forgot(browser, email: str = EMAIL, account: str = "student", **headers):
    return browser.post("/api/password/forgot", json={"email": email, "account": account}, headers=headers)


def token_of(link: str) -> str:
    return link.split("#token=", 1)[1]


def student_account(client) -> dict:
    """A student account, signed out again, as {"email", "password"}."""
    become_student(client, "Aida Test", EMAIL)
    client.post("/api/student/logout")
    return {"email": EMAIL, "password": STUDENT_PASSWORD}


def sign_in(browser, email: str, password: str, account: str = "student"):
    path = "/api/student/login" if account == "student" else "/api/auth/login"
    return browser.post(path, json={"email": email, "password": password})


def mails(to: str) -> list:
    """The letters to an address, without the one that confirmed a new account (tests/test_confirmation.py)."""
    with closing(db.connect()) as conn:
        return conn.execute("""SELECT subject, body, status FROM notifications
                               WHERE recipient = ? AND subject NOT LIKE '%Confirm your email%' ORDER BY id""",
                            (to,)).fetchall()


# ------------------------------------------------------------ forgotten password
def test_a_student_sets_a_new_password_with_the_link(client):
    student_account(client)
    laptop = TestClient(app)
    assert sign_in(laptop, EMAIL, STUDENT_PASSWORD).status_code == 200      # signed in elsewhere

    answer = forgot(client).json()
    assert answer["success"] and answer["minutes"] == config.PASSWORD_RESET_MINUTES
    link = answer["demoLink"]                    # demo mode without email: the link is on the page
    assert link.startswith(f"{config.BASE_URL}/reset-password.html#token=")
    token = token_of(link)
    assert client.post("/api/password/check", json={"token": token}).json() == {"account": "student", "email": EMAIL}

    done = client.post("/api/password/reset", json={"token": token, "password": NEW_PASSWORD})
    assert done.json() == {"success": True, "account": "student"}
    assert sign_in(client, EMAIL, STUDENT_PASSWORD).status_code == 401
    assert sign_in(client, EMAIL, NEW_PASSWORD).status_code == 200
    assert laptop.get("/api/student/me").json()["loggedIn"] is False         # every other browser is out

    # the link works once
    again = client.post("/api/password/reset", json={"token": token, "password": "another passphrase"})
    assert again.status_code == 400 and again.json()["error"] == passwords.DEAD_LINK


def test_the_answer_does_not_tell_who_has_an_account(client, monkeypatch):
    student_account(client)
    unknown = forgot(client, "nobody@university.edu")
    assert unknown.status_code == 200 and unknown.json() == {"success": True, "minutes": 30, "demoLink": None}
    assert mails("nobody@university.edu") == []
    # a real site (no demo mode): the link only goes by email, the page never shows it
    monkeypatch.setattr(config, "DEMO_MODE", False)
    known = forgot(client)
    assert known.json() == unknown.json()
    assert len(mails(EMAIL)) == 1


def test_the_link_is_never_stored(client, monkeypatch):
    student_account(client)
    token = token_of(forgot(client).json()["demoLink"])
    [mail] = mails(EMAIL)
    assert token not in mail["body"] and "(the link is not kept in the log)" in mail["body"]
    assert mail["subject"] == "[Helping Desk] Set a new password" and mail["body"].startswith("Hello Aida Test,")
    with closing(db.connect()) as conn:
        stored = conn.execute("SELECT * FROM password_resets").fetchone()
    assert token not in tuple(str(value) for value in stored)

    # the letter that really goes out holds the link
    sent = []
    monkeypatch.setattr(config, "EMAIL_ENABLED", True)
    monkeypatch.setattr(config, "SMTP_SECURE", True)
    monkeypatch.setattr("app.emailer.smtplib.SMTP_SSL", lambda *args, **kwargs: FakeServer(sent))
    monkeypatch.setattr(config, "DEMO_MODE", False)
    assert forgot(client).json()["demoLink"] is None
    assert len(sent) == 1 and "/reset-password.html#token=" in sent[0].get_content()
    assert "#token=" not in mails(EMAIL)[-1]["body"]


class FakeServer:
    """Stands in for the mail server: keeps the letters instead of sending them."""

    def __init__(self, sent: list):
        self.sent = sent

    def __enter__(self):
        return self

    def __exit__(self, *problem):
        return False

    def login(self, user, password):
        pass

    def send_message(self, message):
        self.sent.append(message)


def test_the_link_expires_and_a_newer_link_replaces_an_older_one(client):
    student_account(client)
    first = token_of(forgot(client).json()["demoLink"])
    second = token_of(forgot(client).json()["demoLink"])
    assert client.post("/api/password/check", json={"token": first}).status_code == 400
    assert client.post("/api/password/check", json={"token": second}).status_code == 200

    with closing(db.connect()) as conn:
        conn.execute("UPDATE password_resets SET expires_at = ?", (db.to_iso(db.utcnow() - timedelta(minutes=1)),))
        conn.commit()
    late = client.post("/api/password/reset", json={"token": second, "password": NEW_PASSWORD})
    assert late.status_code == 400 and late.json()["error"] == passwords.DEAD_LINK
    assert client.post("/api/password/check", json={"token": "made-up"}).status_code == 400


def test_staff_use_the_link_too_and_lose_the_temporary_password(client, login):
    login("Admin")
    created = client.post("/api/staff", json={"name": "Dana Test", "email": "dana@university.edu",
                                              "department": "IT"}).json()
    browser = TestClient(app)
    as_student = forgot(browser, "dana@university.edu")             # the student kind does not know her
    assert as_student.json()["demoLink"] is None
    token = token_of(forgot(browser, "dana@university.edu", "staff").json()["demoLink"])
    assert browser.post("/api/password/reset", json={"token": token, "password": NEW_PASSWORD}).json()["account"] == "staff"

    assert sign_in(browser, "dana@university.edu", created["temporaryPassword"], "staff").status_code == 401
    person = sign_in(browser, "dana@university.edu", NEW_PASSWORD, "staff").json()
    assert person["mustChangePassword"] is False
    assert browser.get("/api/department/requests").status_code == 200


def test_a_switched_off_account_gets_no_link(client, login):
    person = demo_person("Finance")
    login("Admin")
    staff_id = next(a["id"] for a in client.get("/api/staff").json()["accounts"] if a["email"] == person["email"])
    token = token_of(forgot(client, person["email"], "staff").json()["demoLink"])
    client.patch(f"/api/staff/{staff_id}", json={"active": False})
    assert forgot(client, person["email"], "staff").json()["demoLink"] is None
    assert client.post("/api/password/check", json={"token": token}).status_code == 400   # an older link dies too


def test_links_are_limited_per_address(client):
    student_account(client)
    limit, _ = config.RATE_LIMITS["forgot"]
    assert all(forgot(client).status_code == 200 for _ in range(limit))
    assert forgot(client).status_code == 429


def test_the_letter_and_the_errors_come_in_the_language_of_the_page(client):
    student_account(client)
    token = token_of(forgot(client, **{"X-Language": "kk"}).json()["demoLink"])
    [mail] = mails(EMAIL)
    assert mail["subject"] == "[Helping Desk] Құпия сөзді өзгерту"
    assert mail["body"].startswith("Сәлеметсіз бе, Aida Test!") and "30 минут ішінде" in mail["body"]
    client.post("/api/password/reset", json={"token": token, "password": NEW_PASSWORD})
    dead = client.post("/api/password/check", json={"token": token}, headers={"X-Language": "ru"})
    assert dead.json()["error"] == i18n.TEXTS[passwords.DEAD_LINK]["ru"]


# ---------------------------------------------------- a student's own password
def test_a_student_changes_the_own_password(client):
    become_student(client, "Aida Test", EMAIL)
    laptop = TestClient(app)
    sign_in(laptop, EMAIL, STUDENT_PASSWORD)
    wrong = client.post("/api/student/password", json={"current": "not it", "new": NEW_PASSWORD})
    assert wrong.status_code == 400 and "not correct" in wrong.json()["error"]
    same = client.post("/api/student/password", json={"current": STUDENT_PASSWORD, "new": STUDENT_PASSWORD})
    assert same.status_code == 400
    short = client.post("/api/student/password", json={"current": STUDENT_PASSWORD, "new": "short"})
    assert short.status_code == 400 and short.json()["field"] == "new"

    assert client.post("/api/student/password", json={"current": STUDENT_PASSWORD, "new": NEW_PASSWORD}).status_code == 200
    assert client.get("/api/student/me").json()["loggedIn"]                  # this browser stays in
    assert laptop.get("/api/student/me").json()["loggedIn"] is False         # the other one is out
    assert sign_in(laptop, EMAIL, NEW_PASSWORD).status_code == 200


def test_a_demo_student_with_an_own_password_is_not_listed_any_more(client):
    person = client.get("/api/config").json()["demoStudents"][0]
    assert sign_in(client, person["email"], person["password"]).status_code == 200
    client.post("/api/student/password", json={"current": person["password"], "new": NEW_PASSWORD})
    listed = [student["email"] for student in client.get("/api/config").json()["demoStudents"]]
    assert person["email"] not in listed and len(listed) == len(config.DEMO_STUDENTS) - 1


# -------------------------------------------------- admin: student accounts
def students_list(client) -> list[dict]:
    return client.get("/api/students").json()["students"]


def test_only_an_admin_sees_the_students(client, login):
    assert client.get("/api/students").status_code == 401
    login("IT")
    assert client.get("/api/students").status_code == 403
    login("Admin")
    listed = students_list(client)
    assert {s["email"] for s in listed} >= {email for _, email, _ in config.DEMO_STUDENTS}
    assert all("password" not in key.lower() or key == "mustChangePassword" for s in listed for key in s)


def test_admin_gives_a_temporary_password_that_has_to_be_replaced(client, submit, login):
    submit("The Wi-Fi in the dormitory does not work since Monday", email=EMAIL)
    client.post("/api/student/logout")
    login("Admin")
    student = next(s for s in students_list(client) if s["email"] == EMAIL)
    assert student["requests"] == 1 and student["active"] and not student["mustChangePassword"]
    result = client.post(f"/api/students/{student['id']}/reset-password").json()
    temporary = result["temporaryPassword"]
    assert result["student"]["mustChangePassword"] and len(temporary) >= 12

    browser = TestClient(app)
    assert sign_in(browser, EMAIL, STUDENT_PASSWORD).status_code == 401
    assert sign_in(browser, EMAIL, temporary).json()["mustChangePassword"] is True
    # nothing else works until the student has an own password again
    assert browser.get("/api/student/requests").status_code == 403
    assert browser.post("/api/requests", json={"subject": "Help", "problem": "My grades are not visible"}).status_code == 403
    assert browser.post("/api/student/password", json={"current": temporary, "new": NEW_PASSWORD}).status_code == 200
    assert browser.get("/api/student/me").json()["mustChangePassword"] is False
    assert len(browser.get("/api/student/requests").json()) == 1


def test_admin_switches_a_student_off_and_on(client, login):
    become_student(client, "Aida Test", EMAIL)
    laptop = TestClient(app)
    sign_in(laptop, EMAIL, STUDENT_PASSWORD)
    login("Admin")
    student = next(s for s in students_list(client) if s["email"] == EMAIL)
    off = client.patch(f"/api/students/{student['id']}", json={"active": False}).json()
    assert off["active"] is False and off["canSignIn"] is False
    assert laptop.get("/api/student/me").json()["loggedIn"] is False         # out at once
    assert sign_in(laptop, EMAIL, STUDENT_PASSWORD).status_code == 401
    assert forgot(laptop).json()["demoLink"] is None
    client.patch(f"/api/students/{student['id']}", json={"active": True})
    assert sign_in(laptop, EMAIL, STUDENT_PASSWORD).status_code == 200
    assert client.patch("/api/students/999999", json={"active": False}).status_code == 404


# ------------------------------------------------------- university addresses
def test_only_university_addresses_register(client, monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_EMAIL_DOMAINS", ["sdu.edu.kz"])
    body = {"name": "Aida Test", "password": STUDENT_PASSWORD, "consent": True}
    for email, allowed in [("aida@sdu.edu.kz", True), ("dana@stu.sdu.edu.kz", True),
                           ("aida@gmail.com", False), ("aida@notsdu.edu.kz", False), ("aida@sdu.edu.kz.evil.com", False)]:
        answer = client.post("/api/student/register", json={**body, "email": email})
        assert (answer.status_code == 200) == allowed, email
        client.post("/api/student/logout")
    assert client.get("/api/config").json()["emailDomains"] == ["sdu.edu.kz"]


def test_sdu_is_the_default_domain():
    """Without ALLOWED_EMAIL_DOMAINS in .env only the university's addresses register
    (the tests run with an empty value, which lets in any address)."""
    source = (config.BASE_DIR / "app" / "config.py").read_text(encoding="utf-8")
    assert 'os.getenv("ALLOWED_EMAIL_DOMAINS", "sdu.edu.kz")' in source
