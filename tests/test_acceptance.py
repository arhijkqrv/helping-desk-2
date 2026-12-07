"""Customer acceptance tests (QA tests) of the seven user stories, written in Gherkin.

The Given/When/Then scenarios of the QA sheets of the user-story workbook (US1QATest ... US7QATest)
and the constraints of the story sheets are in tests/acceptance/*.feature, in the words of the
workbook. This file reads those files and runs every scenario as one test: each Given, When, Then
or And line is matched to the Python function below that has the same words, the way Cucumber
or pytest-bdd do it, but without an extra package.

The steps act like the real users: the student and the department use two different browsers
and only the API of the site, as the pages do.

    python -m pytest tests/test_acceptance.py -v      one line per scenario
"""

import re
from collections.abc import Callable
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import config, db, routing, services
from app.ai import classifier, pipeline
from app.main import app
from scripts.demo_faq import DEMO_FAQ
from tests.conftest import become_student, demo_person

FEATURES = Path(__file__).resolve().parent / "acceptance"
STUDENT = ("Aruzhan Test", "aruzhan@university.edu")
OTHER_STUDENT = ("Dias Test", "dias@university.edu")
PORTAL = "I can't log in to the student portal, the password reset link does not work"
SCHOLARSHIP = "Не пришла стипендия в этом месяце, хотя у всех уже есть"
HOT_WATER = "Жатақханада ыстық су жоқ, үш күн болды"
QUESTION = "What does the page say when you open the link?"
PICTURE = b"\x89PNG\r\n\x1a\n" + bytes(64)          # the first bytes make it a PNG for the site
# the example answers of the FAQ (scripts/demo_faq.py), in English
EXAMPLE_ANSWERS = {versions["en"][0]: (category, versions["en"][1]) for category, versions in DEMO_FAQ}
TRAINING_DEFECTS = {"a request goes to the wrong department": "department"}      # app/system_check.py


# -------------------------------------------------------------- the feature files
def read_features() -> list[dict]:
    """Every scenario of tests/acceptance: its name, the feature and the step lines."""
    scenarios = []
    for path in sorted(FEATURES.glob("*.feature")):
        feature = None
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            line = line.strip()
            keyword, _, words = line.partition(" ")
            if keyword == "Feature:":
                feature = words
            elif keyword == "Scenario:":
                scenarios.append({"name": words, "feature": feature, "file": path.name, "steps": []})
            elif keyword in ("Given", "When", "Then", "And", "But") and scenarios:
                scenarios[-1]["steps"].append((keyword, words, number))
    return scenarios


STEPS: list[tuple[re.Pattern, Callable]] = []


def step(pattern: str):
    """Connect the words of a step line with the function that does it."""
    def register(function: Callable) -> Callable:
        STEPS.append((re.compile(pattern + "$"), function))
        return function
    return register


class World:
    """What one scenario has done and seen so far."""

    def __init__(self, student: TestClient, desk: TestClient):
        self.student = student          # the browser of the student
        self.desk = desk                # the browser of a department member or the admin
        self.sent: dict = {}            # the answer of the site to the last request sent
        self.subject = self.text = ""
        self.response = None
        self.row: dict = {}
        self.seen: dict = {}            # anything else the next steps need

    @property
    def code(self) -> str:
        return self.sent["trackingCode"]


SCENARIOS = read_features()


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[scenario["name"] for scenario in SCENARIOS])
def test_scenario(scenario, client):
    world = World(client, TestClient(app))
    for keyword, words, line in scenario["steps"]:
        for pattern, function in STEPS:
            found = pattern.match(words)
            if found:
                function(world, *found.groups())
                break
        else:
            pytest.fail(f"{scenario['file']}:{line}: no step does \"{keyword} {words}\"")


def test_every_story_of_the_workbook_has_its_scenarios():
    """Three scenarios per story from the QA sheets (US6 scenario 3 has two branches), plus the
    constraints of the story sheets (C)."""
    names = [scenario["name"].split()[0] for scenario in SCENARIOS]
    for story in range(1, 8):
        assert {f"US{story}-1", f"US{story}-2"} <= set(names), story
        assert f"US{story}-3" in names or f"US{story}-3a" in names, story
    assert len(names) == len(set(names)) == 25


# --------------------------------------------------------------------- helpers
def subject_of(text: str) -> str:
    """A subject the way students write one: the first four words."""
    return " ".join(text.split()[:4])


def send(world: World, subject: str, text: str) -> dict:
    """The student sends the request form."""
    become_student(world.student, *STUDENT)
    world.response = world.student.post("/api/requests", json={"subject": subject, "problem": text})
    assert world.response.status_code == 200, world.response.text
    world.sent, world.subject, world.text = world.response.json(), subject, text
    return world.sent


def stored(code: str) -> dict:
    with closing(db.connect()) as conn:
        return dict(conn.execute("SELECT * FROM requests WHERE tracking_code = ?", (code,)).fetchone())


def stored_requests() -> int:
    with closing(db.connect()) as conn:
        return conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0]


def department_named(label: str) -> str:
    """The department that people see as `label` ("Student Support" is "Other")."""
    return next(name for name in config.DEPARTMENTS if routing.label(name) == label)


def sign_in(browser: TestClient, department: str) -> None:
    """A demo member of the department ("Admin" = the admin) signs in to the desk."""
    person = demo_person(department)
    answer = browser.post("/api/auth/login", json={"email": person["email"], "password": person["password"]})
    assert answer.status_code == 200, answer.text


def card_of(browser: TestClient, code: str) -> dict | None:
    """The request in the queue of the signed-in desk member, found by its ID."""
    cards = browser.get("/api/department/requests", params={"q": code}).json()["requests"]
    return next((card for card in cards if card["trackingCode"] == code), None)


def analytics(browser: TestClient) -> dict:
    return browser.get("/api/analytics", params={"days": 30}).json()


# ------------------------------------------------------------ US1 submit a request
@step(r"the student is (?:logged in and the request form is available|on the request form)")
def logged_in(world: World):
    become_student(world.student, *STUDENT)
    assert world.student.get("/api/student/me").json()["loggedIn"]
    assert world.student.get("/").status_code == 200


@step(r'the student enters the subject "([^"]+)" and the description "([^"]+)" and selects Submit')
def enters(world: World, subject: str, text: str):
    send(world, subject, text)


@step(r"the system validates the data, creates the request and assigns a unique request ID")
def created(world: World):
    assert re.fullmatch(r"HD-[A-Z2-9]{5}-[A-Z2-9]{5}", world.code)
    assert stored(world.code)["problem"] == world.text               # stored as the student wrote it
    again = world.student.post("/api/requests", json={"subject": world.subject, "problem": world.text})
    assert again.json()["trackingCode"] != world.code               # the same text again: another ID


@step(r'the system displays a confirmation with the ID, the subject "([^"]+)" and the status "([^"]+)"')
def confirmation(world: World, subject: str, status: str):
    page = world.student.get(f"/api/track/{world.code}").json()     # what the confirmation page shows
    assert (world.sent["subject"], world.sent["status"]) == (subject, status)
    assert (page["trackingCode"], page["subject"], page["status"]) == (world.code, subject, status)


@step(r"the student leaves the subject empty and selects Submit")
def empty_subject(world: World):
    world.response = world.student.post("/api/requests", json={"subject": "", "problem": "The Wi-Fi in the library does not work"})


@step(r'the system prevents submission and clearly indicates the missing required field "([^"]+)"')
def refused(world: World, field: str):
    assert world.response.status_code == 400
    assert world.response.json()["field"] == field and world.response.json()["error"]


@step(r"no request is stored")
def nothing_stored(world: World):
    assert stored_requests() == 0


@step(r'a valid request with the subject "([^"]+)" has been submitted')
def submitted(world: World, subject: str):
    send(world, subject, "The Wi-Fi in the library does not work since this morning")


@step(r"the student opens the request list")
def request_list(world: World):
    world.seen["list"] = world.student.get("/api/student/requests").json()


@step(r'the newly created request appears with its ID, the subject "([^"]+)" and the status "([^"]+)"')
def listed(world: World, subject: str, status: str):
    assert [(line["trackingCode"], line["subject"], line["status"]) for line in world.seen["list"]] == [
        (world.code, subject, status)]


# --------------------------------------------------- US2 classify and prioritize
@step(r'a request has been submitted with (?:text clearly related to course registration|information indicating '
      r'an urgent problem|ambiguous text that does not match a category confidently): "([^"]+)"')
def submitted_text(world: World, text: str):
    send(world, subject_of(text), text)


@step(r"the AI (?:classification|priority detection) process runs")
def ai_runs(world: World):
    """The AI reads every request when it is sent; its answer is stored with the request."""
    world.row = stored(world.code)
    again = pipeline.triage(f"{world.subject}\n{world.text}")
    assert (world.row["ai_category"], world.row["ai_priority"]) == (again.category, again.priority)


@step(r'the system assigns the category "([^"]+)" and stores it with the request')
def category(world: World, name: str):
    assert world.row["category"] == world.row["ai_category"] == world.sent["category"] == name


@step(r'the system assigns the priority "([^"]+)", one level above "([^"]+)", and stores the priority')
def priority(world: World, level: str, below: str):
    assert config.PRIORITIES.index(level) == config.PRIORITIES.index(below) + 1
    assert world.row["priority"] == world.row["ai_priority"] == world.sent["priority"] == level


@step(r'staff see the reason "([^"]+)" next to the priority')
def reason(world: World, signal: str):
    sign_in(world.desk, "Admin")
    assert signal in card_of(world.desk, world.code)["ai"]["signals"]


@step(r"the system marks the request as Needs Review rather than silently making an unreliable classification")
def needs_review(world: World):
    assert world.row["needs_review"] and world.row["ai_needs_review"]
    assert world.row["ai_confidence"] < classifier.threshold()


@step(r'the request waits in the queue of "([^"]+)" with the workflow "([^"]+)"')
def waits_in(world: World, label: str, workflow: str):
    sign_in(world.desk, department_named(label))
    card = card_of(world.desk, world.code)
    assert (card["departmentLabel"], card["workflowLabel"], card["needsReview"]) == (label, workflow, True)


# ------------------------------------------------------------------ US3 routing
@step(r'a request has a valid category and priority: "([^"]+)"')
def valid_request(world: World, text: str):
    send(world, subject_of(text), text)
    assert world.sent["category"] in config.CATEGORIES and world.sent["priority"] in config.PRIORITIES


@step(r"the routing (?:workflow is triggered|process completes)")
def routing_done(world: World):
    """Routing is part of sending; the emails go out after the answer to the student (a background
    task of FastAPI, which the test client finishes before it returns)."""
    world.row = stored(world.code)


@step(r'the request is assigned to the university unit mapped to that category: "([^"]+)"')
def mapped(world: World, label: str):
    assert world.row["department"] == routing.route(world.row["category"], False) == department_named(label)


@step(r'the request is in the queue of "([^"]+)" and not in the queue of "([^"]+)"')
def only_there(world: World, label: str, other: str):
    sign_in(world.desk, department_named(label))
    assert card_of(world.desk, world.code)
    sign_in(world.desk, department_named(other))
    assert card_of(world.desk, world.code) is None


@step(r'a request has been successfully routed to "([^"]+)"')
def routed_to(world: World, label: str):
    send(world, "Portal login", PORTAL)
    assert world.sent["department"] == department_named(label)


@step(r"the responsible unit receives a notification about the new request in its mailbox")
def notified(world: World):
    with closing(db.connect()) as conn:
        mailbox = services.department_email(conn, world.row["department"])
        mails = conn.execute("SELECT recipient, subject FROM notifications WHERE request_id = ?",
                             (world.row["id"],)).fetchall()
    assert any(mail["recipient"] == mailbox and f"request #{world.row['id']}" in mail["subject"] for mail in mails)


@step(r'a request is assigned to "([^"]+)" and a staff member of "([^"]+)" has permission to reassign it')
def assigned(world: World, label: str, staff_label: str):
    routed_to(world, label)
    sign_in(world.desk, department_named(staff_label))
    world.seen["card"] = card_of(world.desk, world.code)


@step(r'the staff member selects another responsible unit: "([^"]+)"')
def reassign(world: World, label: str):
    world.response = world.desk.patch(f"/api/department/requests/{world.seen['card']['id']}",
                                      json={"department": department_named(label)})
    assert world.response.status_code == 200, world.response.text


@step(r'the system updates the assignment to "([^"]+)" and keeps the request available for processing')
def moved(world: World, label: str):
    assert stored(world.code)["department"] == department_named(label)
    assert card_of(world.desk, world.code) is None                   # it left the old department
    sign_in(world.desk, department_named(label))
    assert card_of(world.desk, world.code)["status"] != "Resolved"


@step(r"the request history records the move")
def move_recorded(world: World):
    events = world.desk.get(f"/api/department/requests/{world.seen['card']['id']}/events").json()
    assert "Moved from IT to Finance" in [event["message"] for event in events]


@step(r'the routing rule for the category "([^"]+)" has been removed')
def no_rule(world: World, category_name: str):
    with closing(db.connect()) as conn:               # the client fixture puts the rules back for the next test
        conn.execute("DELETE FROM routing_rules WHERE category = ?", (category_name,))
        conn.commit()
        routing.load(conn)


@step(r'a student sends a request of that category: "([^"]+)"')
def sends_of_category(world: World, text: str):
    send(world, "Portal login", text)


@step(r'the request goes to "([^"]+)" so that a person decides where it belongs')
def to_a_person(world: World, label: str):
    assert world.sent["category"] == "IT" and world.sent["department"] == department_named(label)
    sign_in(world.desk, department_named(label))
    assert card_of(world.desk, world.code)


# ------------------------------------------------------ US4 tracking and analytics
@step(r'the student has an existing request with the subject "([^"]+)"')
def existing(world: World, subject: str):
    send(world, subject, "I lost my student ID card, how do I get a new one?")


@step(r"the student opens the request details")
def details(world: World):
    world.seen["page"] = world.student.get(f"/api/track/{world.code}").json()


@step(r'the system displays the current request status "([^"]+)" and basic request information')
def shows_status(world: World, status: str):
    page = world.seen["page"]
    assert (page["trackingCode"], page["status"], page["subject"], page["problem"]) == (
        world.code, status, world.subject, world.text)
    assert page["departmentLabel"] and page["createdAt"] and page["dueAt"]


@step(r"a request exists and a staff member of its department is signed in")
def exists_with_staff(world: World):
    send(world, "Portal login", PORTAL)
    sign_in(world.desk, world.sent["department"])
    world.seen["card"] = card_of(world.desk, world.code)


@step(r'the staff member updates the request status to "([^"]+)"')
def update_status(world: World, status: str):
    world.response = world.desk.patch(f"/api/department/requests/{world.seen['card']['id']}", json={"status": status})
    assert world.response.status_code == 200, world.response.text


@step(r"the new status is stored and the status history records the change")
def history(world: World):
    assert stored(world.code)["status"] == "In Progress"
    events = [event["message"] for event in world.student.get(f"/api/track/{world.code}").json()["events"]]
    assert events == ["Request submitted", "Sent to IT", "IT started working on it"]


@step(r"the administrator is authorized to view analytics and three requests have been sent")
def three_requests(world: World):
    for subject, text in (("Portal login", PORTAL), ("Стипендия", SCHOLARSHIP), ("Ыстық су жоқ", HOT_WATER)):
        send(world, subject, text)
    sign_in(world.desk, "Admin")


@step(r"the administrator opens the analytics section")
def opens_analytics(world: World):
    world.seen["numbers"] = analytics(world.desk)


@step(r"the system displays request statistics such as volume, categories, priorities and statuses")
def statistics(world: World):
    numbers = world.seen["numbers"]
    assert numbers["totals"]["total"] == 3
    for part in ("byCategory", "byPriority", "byStatus", "byDepartment", "byLanguage"):
        assert sum(line["count"] for line in numbers[part]) == 3, part
    counted = {line["label"]: line["count"] for line in numbers["byCategory"]}
    assert counted["IT"] == counted["Finance"] == counted["Accommodation"] == 1
    assert {line["label"]: line["count"] for line in numbers["byStatus"]}["New"] == 3


@step(r"another student has a request")
def foreign_request(world: World):
    other = TestClient(app)
    become_student(other, *OTHER_STUDENT)
    world.seen["foreign"] = other.post("/api/requests", json={"subject": "Portal login", "problem": PORTAL}).json()
    become_student(world.student, *STUDENT)


@step(r"the student tries to open that request by its ID")
def tries_foreign(world: World):
    world.response = world.student.get(f"/api/track/{world.seen['foreign']['trackingCode']}")


@step(r"the system does not show the request of the other student")
def not_shown(world: World):
    assert world.response.status_code == 404 and "problem" not in world.response.json()


# ------------------------------------------------------------------------ US5 FAQ
def publish(world: World, question: str) -> dict:
    """A member of the department of the example answer publishes it in English."""
    category_name, answer = EXAMPLE_ANSWERS[question]
    sign_in(world.desk, routing.route(category_name, False))
    created_answer = world.desk.post("/api/faq", json={"category": category_name, "language": "en",
                                                       "question": question, "answer": answer, "published": True})
    assert created_answer.status_code == 200, created_answer.text
    world.seen["article"] = created_answer.json()
    return world.seen["article"]


def suggestions(world: World, text: str) -> list[int]:
    return [article["id"] for article in world.student.post("/api/faq/suggest", json={"text": text}).json()]


@step(r"the student is logged in and the FAQ has a published answer about a lost student ID card")
def faq_ready(world: World):
    publish(world, "I lost my student ID card")
    become_student(world.student, *STUDENT)


@step(r'the student types "([^"]+)" in the request form')
def types(world: World, text: str):
    world.seen["suggested"] = suggestions(world, text)


@step(r"the system shows the matching FAQ answer under the form before the request is sent")
def suggested(world: World):
    assert world.seen["article"]["id"] in world.seen["suggested"]
    assert stored_requests() == 0


@step(r"a similar FAQ answer is shown under the request form")
def shown_under_the_form(world: World):
    faq_ready(world)
    types(world, "I lost my student ID card, what should I do?")
    suggested(world)
    sign_in(world.desk, "Admin")
    world.seen["solved before"] = analytics(world.desk)["faq"]["solvedWithoutRequest"]


@step(r'the student opens the answer and selects "Yes, I do not need to send a request"')
def helped(world: World):
    article = world.seen["article"]["id"]
    assert world.student.post(f"/api/faq/{article}/view").status_code == 200
    assert world.student.post(f"/api/faq/{article}/feedback", json={"helpful": True, "source": "form"}).status_code == 200


@step(r'no request is created and the "Solved by the FAQ" counter in analytics increases by one')
def solved_by_faq(world: World):
    assert stored_requests() == 0
    assert analytics(world.desk)["faq"]["solvedWithoutRequest"] == world.seen["solved before"] + 1


@step(r'a staff member of "([^"]+)" is logged in and opens the FAQ editor')
def editor(world: World, label: str):
    sign_in(world.desk, department_named(label))
    assert world.desk.get("/api/faq/manage").status_code == 200


@step(r"the staff member adds a question and an answer for the department's category and publishes it")
def adds_answer(world: World):
    publish(world, "How can I talk to a psychologist?")


@step(r"the answer appears on the FAQ page in its language and can be found by search")
def on_the_faq_page(world: World):
    article = world.seen["article"]
    public = world.student.get("/api/faq").json()["articles"]
    assert [(item["id"], item["language"]) for item in public] == [(article["id"], "en")]
    assert article["id"] in suggestions(world, "how can I talk to a psychologist")


@step(r"staff of another department cannot change it")
def foreign_department(world: World):
    article = world.seen["article"]
    sign_in(world.desk, "Finance")
    body = {key: article[key] for key in ("category", "language", "question", "answer")}
    assert world.desk.put(f"/api/faq/{article['id']}", json={**body, "answer": "Changed by Finance"}).status_code == 404
    assert world.student.get("/api/faq").json()["articles"][0]["answer"] == article["answer"]


# -------------------------------------------------- US6 conversation and feedback
def in_progress(world: World):
    send(world, "Portal login", PORTAL)
    sign_in(world.desk, world.sent["department"])
    world.seen["card"] = card_of(world.desk, world.code)
    update_status(world, "In Progress")


def staff_writes(world: World, body: dict) -> None:
    answer = world.desk.post(f"/api/department/requests/{world.seen['card']['id']}/messages", json=body)
    assert answer.status_code == 200, answer.text


@step(r"a request is In Progress and the staff member needs more information from the student")
def needs_more(world: World):
    in_progress(world)


@step(r"the staff member sends a question with \"After sending: wait for the student's answer\"")
def asks(world: World):
    staff_writes(world, {"body": QUESTION, "then": "wait"})


@step(r'the status becomes "([^"]+)" and the deadline clock stops')
def waiting(world: World, status: str):
    row = stored(world.code)
    assert row["status"] == status and row["waiting_since"]
    card = card_of(world.desk, world.code)
    assert card["waitingSince"] and not card["overdue"]


@step(r'the student sees the question with a "New answer" label')
def new_answer(world: World):
    line = world.student.get("/api/student/requests").json()[0]
    assert line["trackingCode"] == world.code and line["unread"] and line["waitingForStudent"]
    page = world.student.get(f"/api/track/{world.code}").json()
    assert page["messages"][-1]["body"] == QUESTION


@step(r"the request has been Waiting for student for one hour")
def waited_an_hour(world: World):
    in_progress(world)
    asks(world)
    with closing(db.connect()) as conn:          # the question was asked an hour ago
        conn.execute("UPDATE requests SET waiting_since = ? WHERE tracking_code = ?",
                     (db.to_iso(db.utcnow() - timedelta(hours=1)), world.code))
        conn.commit()
    world.seen["due before"] = stored(world.code)["due_at"]


@step(r"the student writes an answer on the request page and attaches a PNG file")
def answers_with_file(world: World):
    assert world.student.post(f"/api/track/{world.code}/messages",
                              json={"body": "It says that the link is no longer valid."}).status_code == 200
    attached = world.student.post(f"/api/track/{world.code}/files?quiet=1", content=PICTURE,
                                  headers={"X-File-Name": "screenshot.png"})
    assert attached.status_code == 200, attached.text


@step(r'the status returns to "([^"]+)" and the deadline moves by the waiting time')
def back_in_progress(world: World, status: str):
    row = stored(world.code)
    moved_by = db.from_iso(row["due_at"]) - db.from_iso(world.seen["due before"])
    assert row["status"] == status
    assert timedelta(minutes=59) <= moved_by <= timedelta(minutes=61)    # every hour counts in the tests


@step(r'the staff queue shows "Student replied" with the attached file')
def student_replied(world: World):
    card = card_of(world.desk, world.code)
    assert card["awaitingStaff"]
    messages = world.desk.get(f"/api/department/requests/{card['id']}/messages").json()
    file = next(message["file"] for message in messages if "file" in message)
    assert file["name"] == "screenshot.png" and world.desk.get(file["url"]).content == PICTURE


@step(r"the department has resolved the request")
def resolved(world: World):
    in_progress(world)
    staff_writes(world, {"body": "We have sent you a new link, please try it.", "then": "resolve"})
    assert stored(world.code)["status"] == "Resolved"


@step(r"the student rates the answer with (\d) of 5")
def rates(world: World, stars: str):
    world.seen["stars"] = int(stars)
    world.response = world.student.post(f"/api/track/{world.code}/rating", json={"rating": int(stars)})
    assert world.response.status_code == 200, world.response.text


@step(r"the rating is saved and shown in analytics")
def rating_saved(world: World):
    assert stored(world.code)["rating"] == world.seen["stars"]
    sign_in(world.desk, "Admin")
    satisfaction = analytics(world.desk)["satisfaction"]
    assert (satisfaction["ratings"], satisfaction["average"]) == (1, world.seen["stars"])


@step(r'the student selects "The problem is not solved" within 7 days')
def reopens(world: World):
    world.response = world.student.post(f"/api/track/{world.code}/reopen", json={"body": "The new link does not work either."})
    assert world.response.status_code == 200, world.response.text


@step(r'the request returns to "([^"]+)" in the same department')
def returns(world: World, status: str):
    row = stored(world.code)
    assert (row["status"], row["department"], row["reopened_count"]) == (status, world.sent["department"], 1)
    assert card_of(world.desk, world.code)["reopenedCount"] == 1


@step(r"a staff member left an internal note with a PNG file in the student's request")
def note_with_file(world: World):
    in_progress(world)
    staff_writes(world, {"body": "Checked the logs of the portal.", "internal": True})
    attached = world.desk.post(f"/api/department/requests/{world.seen['card']['id']}/files?internal=1&quiet=1",
                               content=PICTURE, headers={"X-File-Name": "logs.png"})
    note = next(message for message in attached.json()["messages"] if "file" in message)
    assert note["internal"]
    world.seen["note file"] = note["file"]["url"].rsplit("/", 1)[1]


@step(r"the student opens the request and tries to open the file of the note")
def tries_the_note(world: World):
    world.seen["page"] = world.student.get(f"/api/track/{world.code}").json()
    world.response = world.student.get(f"/api/track/{world.code}/files/{world.seen['note file']}")


@step(r"the student does not see the note and the file does not open")
def note_hidden(world: World):
    bodies = [message["body"] for message in world.seen["page"]["messages"]]
    assert "Checked the logs of the portal." not in bodies and not any("logs.png" in body for body in bodies)
    assert world.response.status_code == 404


@step(r"a file of a forbidden type from the student is refused")
def forbidden_file(world: World):
    answer = world.student.post(f"/api/track/{world.code}/files", content=b"#!/bin/sh\necho hello\n",
                                headers={"X-File-Name": "script.sh"})
    assert answer.status_code == 400 and "PNG, JPG" in answer.json()["error"]


# ----------------------------------------------------------- US7 integration
@step(r"stories 1-4 are integrated and a student account is available")
def integrated(world: World):
    become_student(world.student, *STUDENT)


@step(r"the student submits a request and the system processes it through classification, routing and status tracking")
def whole_flow(world: World):
    in_progress(world)
    staff_writes(world, {"body": "We are checking it and will write to you today."})


@step(r"the request keeps the same ID and relevant information throughout the complete workflow and reaches the correct department")
def same_everywhere(world: World):
    row, card = stored(world.code), card_of(world.desk, world.code)
    page = world.student.get(f"/api/track/{world.code}").json()
    line = world.student.get("/api/student/requests").json()[0]
    assert row["department"] == routing.route(row["category"], False) == card["department"] == page["department"] == "IT"
    for view in (card, page):
        assert (view["trackingCode"], view["subject"], view["problem"]) == (world.code, "Portal login", PORTAL)
    assert (line["trackingCode"], line["subject"]) == (world.code, "Portal login")
    assert line["status"] == page["status"] == card["status"] == "In Progress"
    sign_in(world.desk, "Admin")
    assert {item["label"]: item["count"] for item in analytics(world.desk)["byDepartment"]}["IT"] == 1


@step(r'a defect exists in one stage of the integrated workflow: "([^"]+)"')
def defect_exists(world: World, name: str):
    world.seen["defect"] = TRAINING_DEFECTS[name]
    sign_in(world.desk, "Admin")


@step(r"the end-to-end test is executed")
def end_to_end_runs(world: World):
    world.seen["result"] = world.desk.post("/api/check/run", json={"defect": world.seen["defect"]}).json()


@step(r'the test identifies the incorrect behavior at the stage "([^"]+)" and the defect is recorded with the expected and the actual result')
def identified(world: World, stage: str):
    result = world.seen["result"]
    first = result["failed"][0]
    assert first["stage"] == stage and first["expected"] != first["actual"] and result["severity"]


@step(r"a previously detected integration defect has been fixed")
def fixed(world: World):
    defect_exists(world, "a request goes to the wrong department")
    end_to_end_runs(world)
    assert world.seen["result"]["failed"]                          # it was found
    world.seen["before"] = world.seen["result"]


@step(r"the relevant integration and regression tests are executed again")
def run_again(world: World):
    world.seen["after"] = world.desk.post("/api/check/run", json={}).json()


@step(r"the corrected workflow passes and previously working functionality remains unaffected")
def regression(world: World):
    before, after = world.seen["before"], world.seen["after"]
    assert after["failed"] == [] and set(after["results"]) == set(before["results"])
    assert all(after["results"][check] for check, passed in before["results"].items() if passed)
