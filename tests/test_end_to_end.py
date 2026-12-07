"""User story 7 (user story 5 until 23 November 2026, so the tests keep their names test_us5_...):
the whole request flow, from the form to the answer.

QA scenario US7-1 "Complete end-to-end request flow": a student account sends a request, the AI
classifies it, routing gives it to a department, the department works on it and the student
follows every step. The FAIL script of the story is checked at every stage: no stage may lose the
request or show different information about it. The cases are typical problems of university
students, written in the three languages of the site (the end-to-end test data of the story card).

The student and the desk use two different browsers, as in real life."""

from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app
from tests.conftest import become_student, demo_person

# problem, subject, the department that must get it
CASES = {
    "IT": ("I can't log in to the student portal, the password reset link does not work",
           "Portal login", "IT"),
    "Finance": ("Не пришла стипендия в этом месяце, хотя у всех уже есть", "Стипендия", "Finance"),
    "Accommodation": ("Жатақханада ыстық су жоқ, үш күн болды", "Ыстық су жоқ", "Accommodation"),
    "Academic": ("Мне нужно пересдать экзамен по математике, как записаться на пересдачу?",
                 "Пересдача экзамена", "Academic"),
    "Student Affairs": ("I lost my student ID card, how do I get a new one?", "Lost student ID",
                        "Student Affairs"),
}
# real words, but the model can not tell the topic: a person at Student Support decides
UNSURE = "My friend told me I should write here about my problem"


@pytest.fixture()
def desk(client):
    """The second browser: a member of the desk. client is the student's browser."""
    return TestClient(app)


def sign_in_desk(browser, department: str) -> dict:
    person = demo_person(department)
    response = browser.post("/api/auth/login", json={"email": person["email"], "password": person["password"]})
    assert response.status_code == 200, response.text
    return response.json()


def find_card(browser, code: str) -> dict:
    """The request in the queue of the signed-in desk member, found by its ID."""
    data = browser.get("/api/department/requests", params={"q": code}).json()
    cards = [card for card in data["requests"] if card["trackingCode"] == code]
    assert len(cards) == 1, f"{code} is not in the queue: {[c['trackingCode'] for c in data['requests']]}"
    return cards[0]


def my_request(student, code: str) -> dict:
    """The line of the request on the student's "My requests" page."""
    lines = [line for line in student.get("/api/student/requests").json() if line["trackingCode"] == code]
    assert len(lines) == 1, f"{code} is not on My requests"
    return lines[0]


def stored(code: str) -> dict:
    with closing(db.connect()) as conn:
        return dict(conn.execute("SELECT * FROM requests WHERE tracking_code = ?", (code,)).fetchone())


@pytest.mark.parametrize("case", list(CASES))
def test_us5_1_complete_end_to_end_request_flow(client, desk, case):
    problem, subject, department = CASES[case]
    student = client

    # 1. Submission: a signed-in student sends the form and gets the request ID at once.
    become_student(student, "Aruzhan Test", "aruzhan@university.edu")
    sent = student.post("/api/requests", json={"subject": subject, "problem": problem}).json()
    code = sent["trackingCode"]
    assert sent["status"] == "New" and sent["subject"] == subject and sent["problem"] == problem

    # 2. Classification and 3. routing: the department of the rule table, no manual check.
    assert sent["department"] == department and not sent["needsReview"]
    row = stored(code)
    assert (row["category"], row["priority"], row["department"]) == (sent["category"], sent["priority"], department)
    assert row["ai_category"] == sent["category"] and row["ai_confidence"] >= 0.6

    # The department sees the same request: same ID, text, category, priority, deadline.
    me = sign_in_desk(desk, department)
    card = find_card(desk, code)
    assert (card["subject"], card["problem"], card["name"]) == (subject, problem, "Aruzhan Test")
    assert (card["category"], card["priority"], card["department"]) == (sent["category"], sent["priority"], department)
    assert card["dueAt"] == sent["dueAt"] and card["status"] == "New" and card["assigneeId"] is None

    # 4. Tracking: the desk takes the request and answers; the student sees every step.
    request_id = card["id"]
    assert desk.post(f"/api/department/requests/{request_id}/assign", json={"staffId": me["id"]}).status_code == 200
    assert desk.patch(f"/api/department/requests/{request_id}", json={"status": "In Progress"}).status_code == 200
    answer = "We are checking it and will write to you today."
    assert desk.post(f"/api/department/requests/{request_id}/messages", json={"body": answer}).status_code == 200

    line = my_request(student, code)
    assert (line["subject"], line["status"]) == (subject, "In Progress")
    seen = student.get(f"/api/track/{code}").json()
    assert (seen["trackingCode"], seen["subject"], seen["problem"]) == (code, subject, problem)
    assert (seen["category"], seen["priority"], seen["department"]) == (sent["category"], sent["priority"], department)
    assert seen["status"] == "In Progress" and seen["messages"][-1]["body"] == answer
    history = [event["message"] for event in seen["events"]]
    assert history == ["Request submitted", f"Sent to {department}", f"{department} started working on it",
                       f"{department} answered"]

    # The desk solves it: the student sees the result and can rate the answer.
    desk.post(f"/api/department/requests/{request_id}/messages", json={"body": "Done, please check.", "then": "resolve"})
    seen = student.get(f"/api/track/{code}").json()
    assert seen["status"] == "Resolved" and seen["canRate"] and my_request(student, code)["status"] == "Resolved"
    assert find_card(desk, code)["status"] == "Resolved"

    # The analytics of the admin count the same request once, in the same department.
    sign_in_desk(desk, "Admin")
    numbers = desk.get("/api/analytics", params={"days": 1}).json()
    assert numbers["totals"]["total"] == 1 and numbers["totals"]["resolved"] == 1
    assert {line["label"]: line["count"] for line in numbers["byDepartment"]}[department] == 1
    assert stored(code)["id"] == request_id                        # one request from start to end


def test_us5_1_a_request_the_ai_is_not_sure_about_reaches_the_right_department(client, desk):
    """The second road through the system: Student Support checks the request by hand and
    sends it on. The ID and the text stay the same; the student sees the new department."""
    student = client
    become_student(student, "Aruzhan Test", "aruzhan@university.edu")
    sent = student.post("/api/requests", json={"subject": "My friend told me", "problem": UNSURE}).json()
    code = sent["trackingCode"]
    assert sent["department"] == "Other" and sent["needsReview"] and sent["departmentLabel"] == "Student Support"

    sign_in_desk(desk, "Other")
    card = find_card(desk, code)
    assert card["needsReview"] and card["problem"] == UNSURE
    assert desk.patch(f"/api/department/requests/{card['id']}", json={"department": "Student Affairs"}).status_code == 200
    assert desk.get("/api/department/requests", params={"q": code}).json()["requests"] == []   # it left Student Support

    sign_in_desk(desk, "Student Affairs")
    moved = find_card(desk, code)
    assert (moved["id"], moved["problem"], moved["needsReview"]) == (card["id"], UNSURE, False)
    seen = student.get(f"/api/track/{code}").json()
    assert seen["department"] == "Student Affairs" and seen["trackingCode"] == code
    assert my_request(student, code)["departmentLabel"] == "Student Affairs"
