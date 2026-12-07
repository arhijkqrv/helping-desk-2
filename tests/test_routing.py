"""Routing rules an admin can change: user story 3 ("routing rules must be configurable by
an administrator", "a request must not be lost when no routing rule matches")."""

from contextlib import closing

from app import config, db, routing
from tests.conftest import queue

PORTAL = "I can't log in to the student portal, the password reset link does not work"
HOT_WATER = "There is no hot water in our dormitory block for three days"
# the model is fairly sure about this one (about 75%): above the trained threshold, below 95%
FAIRLY_SURE = "Can I bring a guest to the dormitory canteen?"


def current(client) -> dict:
    """The rules as a body for PUT /api/routing (admin must be signed in)."""
    view = client.get("/api/routing").json()
    return {"rules": {rule["category"]: rule["department"] for rule in view["rules"]},
            "labels": {department["name"]: department["label"] for department in view["departments"]},
            "triageDepartment": view["triageDepartment"], "threshold": view["threshold"]["override"]}


def change(client, login, **changes) -> dict:
    login("Admin")
    body = current(client)
    for key, value in changes.items():
        if isinstance(value, dict):
            body[key].update(value)
        else:
            body[key] = value
    response = client.put("/api/routing", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_default_rules(client, login):
    login("Admin")
    view = client.get("/api/routing").json()
    assert {rule["category"]: rule["department"] for rule in view["rules"]} == config.CATEGORY_TO_DEPARTMENT
    assert view["triageDepartment"] == "Other" and view["threshold"]["override"] is None
    assert {d["name"]: d["label"] for d in view["departments"]}["Other"] == "Student Support"
    assert view["updatedBy"] is None


def test_only_an_admin_changes_the_rules(client, login):
    assert client.get("/api/routing").status_code == 401
    login("IT")
    assert client.get("/api/routing").status_code == 403
    assert client.put("/api/routing", json={"rules": {}, "labels": {}, "triageDepartment": "IT"}).status_code == 403


def test_us3_it_request_is_routed_to_it_support(client, submit, login):
    """The PASS script of user story 3: "A correctly classified IT request is routed to IT Support"."""
    saved = change(client, login, labels={"IT": "IT Support"})
    assert saved["updatedBy"] == "Aliya Nurlanova" and saved["updatedAt"]
    sent = submit(PORTAL)
    assert (sent["department"], sent["departmentLabel"]) == ("IT", "IT Support")
    tracked = client.get(f"/api/track/{sent['trackingCode']}").json()
    assert "Sent to IT Support" in [event["message"] for event in tracked["events"]]


def test_admin_sends_a_category_to_another_department(client, submit, login):
    before = submit(HOT_WATER)
    assert before["department"] == "Accommodation"
    change(client, login, rules={"Accommodation": "Student Affairs"})
    after = submit(HOT_WATER)
    assert (after["category"], after["department"]) == ("Accommodation", "Student Affairs")

    login("Student Affairs")                       # the new owner sees the new request ...
    assert [card["trackingCode"] for card in queue(client)] == [after["trackingCode"]]
    login("Accommodation")                         # ... and the old one stays where it was
    assert [card["trackingCode"] for card in queue(client)] == [before["trackingCode"]]
    # the FAQ answers of the category move to the new owner as well
    login("Student Affairs")
    created = client.post("/api/faq", json={"category": "Accommodation", "language": "en",
                                            "question": "Is there hot water at night?", "answer": "Yes."})
    assert created.status_code == 200


def test_us3_request_is_not_lost_without_a_rule(client, submit, login):
    with closing(db.connect()) as conn:             # a category that has no rule (any more)
        conn.execute("DELETE FROM routing_rules WHERE category = 'IT'")
        conn.commit()
        routing.load(conn)
    sent = submit(PORTAL)
    assert sent["category"] == "IT" and sent["department"] == "Other"     # a person decides
    login("Other")
    assert [card["trackingCode"] for card in queue(client)] == [sent["trackingCode"]]


def test_threshold_and_manual_review_department(client, submit, login):
    assert not submit(FAIRLY_SURE)["needsReview"]
    change(client, login, threshold=0.95, triageDepartment="Student Affairs")
    strict = submit(FAIRLY_SURE)
    assert strict["needsReview"] and strict["department"] == "Student Affairs"
    assert not submit(PORTAL)["needsReview"]                              # a clear request still goes straight
    login("Admin")
    assert client.get("/api/model").json()["threshold"] == 0.95          # the AI model page shows it too
    change(client, login, threshold=None)                                 # back to the trained value
    assert not submit(FAIRLY_SURE)["needsReview"]


def test_rules_are_validated(client, login):
    login("Admin")
    body = current(client)
    cases = [
        ({"rules": {**body["rules"], "IT": "Cooking"}}, "from the list"),
        ({"rules": {key: value for key, value in body["rules"].items() if key != "IT"}}, "Choose a department for: IT"),
        ({"labels": {**body["labels"], "IT": "  "}}, "needs a name"),
        ({"labels": {**body["labels"], "IT": "Finance"}}, "same name"),
        ({"labels": {**body["labels"], "IT": "x" * 50}}, "too long"),
        ({"threshold": 0.1}, "between 30% and 95%"),
        ({"triageDepartment": "Nowhere"}, "from the list"),
    ]
    for change_, words in cases:
        response = client.put("/api/routing", json={**body, **change_})
        assert response.status_code == 400 and words in response.json()["error"], (change_, response.text)
    assert client.get("/api/routing").json()["updatedBy"] is None          # nothing was saved


def test_moving_keeps_a_category_that_belongs_to_the_department(client, submit, login):
    change(client, login, rules={"Accommodation": "Student Affairs"})
    login("Admin")
    sent = submit(HOT_WATER)
    request_id = next(card["id"] for card in queue(client) if card["trackingCode"] == sent["trackingCode"])
    client.patch(f"/api/department/requests/{request_id}", json={"department": "Finance"})
    client.patch(f"/api/department/requests/{request_id}", json={"department": "Student Affairs"})
    card = next(card for card in queue(client) if card["id"] == request_id)
    # Student Affairs now owns two categories; the request gets the first one that fits
    assert card["department"] == "Student Affairs" and card["category"] in ("Student Affairs", "Accommodation")
