"""The website from the outside: what students and departments can and cannot do."""

import re
from contextlib import closing
from datetime import timedelta

from app import config, db, services
from tests.conftest import become_student, demo_person, queue

PORTAL = "I can't log in to the student portal, the password reset link does not work"
STIPEND = "Не пришла стипендия в этом месяце, хотя у всех уже есть"
HOT_WATER = "Жатақханада ыстық су жоқ, үш күн болды"
# real words, but the model can not tell the topic (about 27% sure): a person decides
UNSURE = "My friend told me I should write here about my problem"


# ------------------------------------------------------------- student: submit
def test_request_is_classified_and_routed(submit):
    answer = submit(PORTAL)
    assert answer["success"] is True
    assert answer["category"] == "IT"
    assert answer["department"] == "IT"
    assert answer["needsReview"] is False
    assert re.fullmatch(r"HD-[A-Z2-9]{5}-[A-Z2-9]{5}", answer["trackingCode"])
    assert answer["slaHours"] in (4, 24, 72, 120)


def test_russian_and_kazakh_requests_are_routed(submit):
    assert submit(STIPEND)["category"] == "Finance"
    assert submit(HOT_WATER)["category"] == "Accommodation"


def test_urgent_request_gets_the_urgent_workflow(submit):
    answer = submit("My exam is tomorrow morning and Moodle does not accept my file. Urgent!")
    assert answer["priority"] == "Urgent"
    assert answer["workflow"] == "urgent_escalation"
    assert answer["slaHours"] == 4


def test_unclear_request_goes_to_manual_review(submit):
    answer = submit(UNSURE)
    assert answer["needsReview"] is True
    assert answer["department"] == "Other"
    assert answer["departmentLabel"] == "Student Support"
    assert answer["workflow"] == "manual_review"


def test_the_student_does_not_choose_the_category(client):
    become_student(client)
    response = client.post("/api/requests", json={
        "subject": "Portal login", "problem": PORTAL, "category": "Finance"})
    assert response.json()["category"] == "IT"


def test_invalid_input_is_rejected_with_a_readable_message(client):
    become_student(client)

    def error(**fields):
        response = client.post("/api/requests", json={"subject": "Portal", "problem": PORTAL, **fields})
        assert response.status_code == 400
        return response.json()

    assert error(subject="   ") == {"error": "Please enter a subject.", "field": "subject"}
    assert "too long" in error(subject="x" * 200)["error"]
    assert error(problem="") == {"error": "Please describe your problem.", "field": "problem"}
    assert "detail" in error(problem="help")["error"]
    assert "too long" in error(problem="x" * 5000)["error"]
    assert error(details="x" * 2000)["field"] == "details"
    # a field that is left out is named, so the page can point at it
    without_subject = client.post("/api/requests", json={"problem": PORTAL})
    assert without_subject.json() == {"error": "Please fill in: Subject.", "field": "subject"}
    without_text = client.post("/api/requests", json={"subject": "Portal"})
    assert without_text.json() == {"error": "Please fill in: Description.", "field": "problem"}


def test_only_json_bodies_are_accepted(client):
    # a form on another website can not send JSON, so this blocks cross-site posts
    become_student(client)
    response = client.post(
        "/api/requests", headers={"Content-Type": "text/plain"},
        content='{"subject":"Portal","problem":"long enough text here"}')
    assert response.status_code == 400


def test_submitting_is_rate_limited(client):
    become_student(client)
    body = {"subject": "Portal", "problem": PORTAL}
    codes = [client.post("/api/requests", json=body).status_code for _ in range(12)]
    assert codes[:10] == [200] * 10
    assert codes[10:] == [429, 429]


# -------------------------------------------------------------- student: track
def test_tracking_shows_status_without_private_data(client, submit):
    code = submit(PORTAL, email="private@university.edu")["trackingCode"]
    response = client.get(f"/api/track/{code.lower()}")      # codes are not case sensitive
    data = response.json()
    assert response.status_code == 200
    assert data["status"] == "New"
    assert [event["message"] for event in data["events"]] == ["Request submitted", "Sent to IT"]
    assert "private@university.edu" not in response.text      # the email is never shown
    assert "confident" not in response.text                   # internal AI notes stay internal


def test_unknown_tracking_code(client):
    response = client.get("/api/track/HD-AAAAA-BBBBB")
    assert response.status_code == 404
    assert "could not find" in response.json()["error"]


def test_only_codes_that_open_nothing_count_as_guessing(client, submit):
    """An open request page asks for news every few seconds (keepFresh in public/common.js), also
    for many students behind one address: only codes that opened nothing are counted."""
    code = submit(PORTAL)["trackingCode"]
    limit = config.RATE_LIMITS["track"][0]
    assert {client.get(f"/api/track/{code}").status_code for _ in range(limit + 5)} == {200}
    guesses = [client.get("/api/track/HD-AAAAA-BBBBB").status_code for _ in range(limit + 1)]
    assert guesses == [404] * limit + [429]
    assert client.get(f"/api/track/{code}").status_code == 429     # the guesser waits, as after wrong passwords


# ------------------------------------------------------------------ staff: auth
def test_dashboard_needs_login(client):
    assert client.get("/api/department/requests").status_code == 401
    assert client.get("/api/analytics").status_code == 401
    assert client.get("/api/model").status_code == 401
    assert client.patch("/api/department/requests/1", json={"status": "Resolved"}).status_code == 401


def test_wrong_password_is_rejected(client):
    email = demo_person("IT")["email"]
    response = client.post("/api/auth/login", json={"email": email, "password": "wrong"})
    assert response.status_code == 401
    assert client.get("/api/auth/me").json()["loggedIn"] is False
    unknown = client.post("/api/auth/login", json={"email": "nobody@desk.example.com", "password": "x"})
    # the same answer for a wrong password and for an unknown email
    assert unknown.status_code == 401 and unknown.json() == response.json()


def test_wrong_passwords_are_rate_limited(client):
    person = demo_person("IT")
    codes = [client.post("/api/auth/login", json={"email": person["email"], "password": "wrong"}).status_code
             for _ in range(11)]
    assert codes == [401] * 10 + [429]
    # after ten wrong guesses even the right password has to wait
    right = client.post("/api/auth/login", json={"email": person["email"], "password": person["password"]})
    assert right.status_code == 429


def test_correct_sign_ins_are_never_limited(client, login):
    # a demo switches between people all the time: that must not look like an attack
    for _ in range(4):
        for department in ("IT", "Finance", "Admin"):
            login(department)
            client.post("/api/auth/logout")
    person = demo_person("IT")
    login("IT")
    wrong = [client.post("/api/auth/password", json={"current": "a wrong guess", "new": "a new password 1"}).status_code
             for _ in range(11)]
    assert wrong == [400] * 10 + [429]                 # guessing the current password is limited as well
    assert client.get("/api/auth/me").json()["email"] == person["email"]


def test_login_and_logout(client, login):
    person = demo_person("IT")
    login("IT")
    me = client.get("/api/auth/me").json()
    assert me["loggedIn"] and me["department"] == "IT" and not me["isAdmin"]
    assert (me["name"], me["email"]) == (person["name"], person["email"])
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").json()["loggedIn"] is False


# -------------------------------------------------------------- staff: requests
def test_department_sees_only_its_own_requests(client, submit, login):
    submit(PORTAL)
    submit(STIPEND)
    login("IT")
    assert [r["category"] for r in queue(client)] == ["IT"]
    login("Finance")
    assert [r["category"] for r in queue(client)] == ["Finance"]
    login("Admin")
    assert sorted(r["category"] for r in queue(client)) == ["Finance", "IT"]


def test_department_can_not_touch_another_departments_request(client, submit, login):
    submit(PORTAL)
    login("Admin")
    request_id = queue(client)[0]["id"]
    login("Finance")
    assert client.patch(f"/api/department/requests/{request_id}", json={"status": "Resolved"}).status_code == 404
    assert client.get(f"/api/department/requests/{request_id}/events").status_code == 404


def test_status_flow_and_timeline(client, submit, login):
    code = submit(PORTAL)["trackingCode"]
    login("IT")
    request_id = queue(client)[0]["id"]

    started = client.patch(f"/api/department/requests/{request_id}", json={"status": "In Progress"}).json()
    assert started["request"]["status"] == "In Progress" and started["request"]["startedAt"]

    done = client.patch(f"/api/department/requests/{request_id}", json={"status": "Resolved"}).json()
    assert done["request"]["status"] == "Resolved" and done["request"]["resolvedAt"]

    tracked = client.get(f"/api/track/{code}").json()
    assert tracked["status"] == "Resolved"
    assert [e["message"] for e in tracked["events"]][-2:] == ["IT started working on it", "Request resolved"]

    assert client.patch(f"/api/department/requests/{request_id}", json={"status": "Done"}).status_code == 400


def test_reassigning_a_misrouted_request(client, submit, login):
    submit(PORTAL)
    login("IT")
    request_id = queue(client)[0]["id"]
    moved = client.patch(f"/api/department/requests/{request_id}", json={"department": "Finance"}).json()["request"]
    assert moved["department"] == "Finance" and moved["category"] == "Finance"
    assert moved["ai"]["category"] == "IT"          # the AI's first answer is kept for analytics
    assert queue(client) == []                      # it left the IT queue
    login("Finance")
    assert [r["id"] for r in queue(client)] == [request_id]
    assert client.patch(f"/api/department/requests/{request_id}", json={"department": "Nowhere"}).status_code == 400


def test_changing_priority_moves_the_deadline(client, submit, login):
    submit("How do I set up the university email on my phone? No rush.")
    login("IT")
    before = queue(client)[0]
    assert before["priority"] == "Low"
    after = client.patch(f"/api/department/requests/{before['id']}", json={"priority": "Urgent"}).json()["request"]
    assert after["priority"] == "Urgent" and after["workflow"] == "urgent_escalation"
    assert after["dueAt"] < before["dueAt"]
    assert after["ai"]["priority"] == "Low"


def test_manual_review_can_be_sent_to_the_right_department(client, submit, login):
    submit(UNSURE)
    login("Other")
    waiting = queue(client)[0]
    assert waiting["needsReview"] and waiting["workflow"] == "manual_review"
    moved = client.patch(f"/api/department/requests/{waiting['id']}", json={"department": "Academic"}).json()["request"]
    assert moved["department"] == "Academic" and not moved["needsReview"] and moved["workflow"] == "standard"


def test_support_desk_can_keep_a_request_from_manual_review(client, submit, login):
    submit(UNSURE)
    login("Other")
    waiting = queue(client)[0]
    kept = client.patch(f"/api/department/requests/{waiting['id']}", json={"status": "In Progress"}).json()["request"]
    assert kept["category"] == "Other" and not kept["needsReview"]


# ------------------------------------------------------- workflow automation
def test_overdue_requests_are_escalated(client):
    with closing(db.connect()) as conn:
        long_ago = db.utcnow() - timedelta(days=10)
        row = services.create_request(conn, "Old", "old@university.edu", PORTAL, now=long_ago)
    assert services.escalate_overdue() == 1
    assert services.escalate_overdue() == 0          # only once per request
    with closing(db.connect()) as conn:
        assert services.get_request(conn, row["id"])["escalated_at"]
        subjects = [n["subject"] for n in conn.execute("SELECT subject FROM notifications")]
    assert any("Overdue" in subject for subject in subjects)


def test_every_email_is_logged_even_without_smtp(client, submit, login):
    submit(PORTAL)      # the emails are written by a background task that has finished by now
    login("Admin")
    log = client.get("/api/notifications").json()
    assert {entry["recipient"] for entry in log} == {"it@example.com", "student@university.edu"}
    assert {entry["status"] for entry in log} == {"not_configured"}
    login("IT")
    assert client.get("/api/notifications").status_code == 403


# -------------------------------------------------------------------- analytics
def test_analytics_counts(client, submit, login):
    submit(PORTAL)
    submit(STIPEND)
    login("IT")
    request_id = queue(client)[0]["id"]
    client.patch(f"/api/department/requests/{request_id}", json={"status": "Resolved"})

    own = client.get("/api/analytics?days=7").json()
    assert own["totals"]["total"] == 1 and own["totals"]["resolved"] == 1
    assert own["sla"]["compliance"] == 1.0
    assert own["ai"]["categoryKept"] == 1.0

    login("Admin")
    everything = client.get("/api/analytics?days=7").json()
    assert everything["totals"]["total"] == 2 and everything["totals"]["open"] == 1
    assert {row["label"]: row["count"] for row in everything["byCategory"]}["Finance"] == 1
    assert len(everything["daily"]) == 8
    assert client.get("/api/analytics?days=7&department=Finance").json()["totals"]["total"] == 1


def test_model_page_data_and_playground(client, login):
    login("IT")
    info = client.get("/api/model").json()
    assert info["metrics"]["category"]["test"]["accuracy"] > 0.5
    assert 0 < info["threshold"] < 1
    tried = client.post("/api/model/classify", json={"text": STIPEND}).json()
    assert tried["category"] == "Finance" and tried["language"] == "ru"
    assert abs(sum(tried["probabilities"].values()) - 1) < 1e-6


# --------------------------------------------------------------------- security
def test_security_headers_and_pages(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "script-src 'self'" in page.headers["content-security-policy"]
    assert page.headers["x-frame-options"] == "DENY"
    assert page.headers["cache-control"] == "no-cache"                  # pages and scripts are never stale
    assert client.get("/styles.css").headers["cache-control"] == "no-cache"
    assert client.get("/api/config").headers["cache-control"] == "no-store"
    assert client.get("/api/nothing-here").json() == {"error": "Not found."}
    assert client.get("/no-such-page.html").status_code == 404


def test_every_page_is_whole(client):
    """Every page opens, loads only scripts that exist and has no leftovers of a broken edit."""
    pages = sorted(config.PUBLIC_DIR.glob("*.html"))
    assert len(pages) >= 12
    for page in pages:
        html = page.read_text(encoding="utf-8")
        assert client.get(f"/{page.name}").status_code == 200, page.name
        assert "\\n" not in html and html.rstrip().endswith("</html>"), page.name
        for source in re.findall(r'<(?:script src|link rel="stylesheet" href)="([^"]+)"', html):
            served = client.get(source)
            assert served.status_code == 200, f"{page.name} -> {source}"
            # browsers do not run a script that is served with a wrong type
            wanted = "text/javascript" if source.endswith(".js") else "text/css"
            assert served.headers["content-type"].startswith(wanted), f"{source}: {served.headers['content-type']}"


def test_demo_passwords_are_listed_only_in_demo_mode(client, monkeypatch):
    listed = client.get("/api/config").json()["demoAccounts"]
    assert len(listed) == len(config.DEMO_STAFF) and {a["department"] for a in listed} >= {"IT", "Admin"}
    assert len(client.get("/api/config").json()["demoStudents"]) == len(config.DEMO_STUDENTS)
    monkeypatch.setattr("app.config.DEMO_MODE", False)
    hidden = client.get("/api/config").json()
    assert "demoAccounts" not in hidden and "demoStudents" not in hidden
