"""Personal accounts: sign-in, temporary passwords, what an admin may do, who owns a request."""

from contextlib import closing

from fastapi.testclient import TestClient

from app import config, db
from app.main import app
from tests.conftest import demo_person, queue

PORTAL = "I can't log in to the student portal, the password reset link does not work"
OWN_PASSWORD = "correct horse battery"


def sign_in(browser, email: str, password: str):
    return browser.post("/api/auth/login", json={"email": email, "password": password})


def new_account(client, login, name="Dana Test", email="dana@university.edu", department="IT") -> dict:
    """The admin creates an account. Returns {"account", "temporaryPassword"}; the admin stays signed in."""
    login("Admin")
    response = client.post("/api/staff", json={"name": name, "email": email, "department": department})
    assert response.status_code == 200, response.text
    return response.json()


def working_account(client, login, **details) -> tuple[TestClient, dict]:
    """A new account whose owner has already chosen a password, signed in in a browser of its own.
    The admin stays signed in in `client`."""
    created = new_account(client, login, **details)
    browser = TestClient(app)
    assert sign_in(browser, created["account"]["email"], created["temporaryPassword"]).status_code == 200
    changed = browser.post("/api/auth/password", json={"current": created["temporaryPassword"], "new": OWN_PASSWORD})
    assert changed.status_code == 200, changed.text
    return browser, created["account"]


def history(client, request_id: int) -> list[dict]:
    return client.get(f"/api/department/requests/{request_id}/events").json()


# --------------------------------------------------------------------- sign-in
def test_everybody_signs_in_with_a_personal_account(client, login):
    person = demo_person("IT")
    assert sign_in(client, person["email"].upper(), person["password"]).status_code == 200    # any letter case
    me = client.get("/api/auth/me").json()
    assert (me["name"], me["email"], me["department"], me["isAdmin"]) == (person["name"], person["email"], "IT", False)
    assert "password" not in str(me).replace("passwordMin", "").replace("mustChangePassword", "").lower()

    admin = login("Admin")
    assert admin["isAdmin"] and admin["department"] is None
    assert client.get("/api/auth/me").json()["name"] == demo_person("Admin")["name"]


def test_new_account_starts_with_a_temporary_password(client, login):
    created = new_account(client, login)
    temporary = created["temporaryPassword"]
    assert len(temporary) >= config.PASSWORD_MIN and created["account"]["mustChangePassword"]
    listing = client.get("/api/staff")
    assert temporary not in listing.text and "pbkdf2" not in listing.text      # shown once, stored as a hash

    assert sign_in(client, "dana@university.edu", temporary).status_code == 200
    assert client.get("/api/auth/me").json()["mustChangePassword"]
    blocked = client.get("/api/department/requests")                # nothing works before a password is chosen
    assert blocked.status_code == 403 and "own password" in blocked.json()["error"]

    def change(current: str, new: str):
        return client.post("/api/auth/password", json={"current": current, "new": new})

    assert "not correct" in change("wrong-password", OWN_PASSWORD).json()["error"]
    assert "at least" in change(temporary, "short").json()["error"]
    assert "differ" in change(temporary, temporary).json()["error"]
    assert change(temporary, OWN_PASSWORD).status_code == 200
    assert client.get("/api/department/requests").status_code == 200        # still signed in, now allowed

    client.post("/api/auth/logout")
    assert sign_in(client, "dana@university.edu", temporary).status_code == 401
    assert sign_in(client, "dana@university.edu", OWN_PASSWORD).status_code == 200


def test_new_password_signs_out_every_other_browser(client, login):
    person = demo_person("Finance")
    login("Finance")
    laptop = TestClient(app)
    assert sign_in(laptop, person["email"], person["password"]).status_code == 200
    assert laptop.get("/api/department/requests").status_code == 200

    changed = client.post("/api/auth/password", json={"current": person["password"], "new": OWN_PASSWORD})
    assert changed.status_code == 200
    assert client.get("/api/department/requests").status_code == 200        # the browser that changed it
    assert laptop.get("/api/department/requests").status_code == 401        # everybody else
    # the account has a private password now, so it is not offered as a demo account any more
    listed = [account["email"] for account in client.get("/api/config").json()["demoAccounts"]]
    assert person["email"] not in listed and len(listed) == len(config.DEMO_STAFF) - 1


# ------------------------------------------------------------- admin: accounts
def test_only_an_admin_manages_accounts(client, login):
    new = {"name": "Eve", "email": "eve@university.edu", "department": "IT"}
    assert client.get("/api/staff").status_code == 401
    assert client.post("/api/staff", json=new).status_code == 401

    me = login("IT")
    assert client.get("/api/staff").status_code == 403
    assert client.post("/api/staff", json=new).status_code == 403
    assert client.patch(f"/api/staff/{me['id']}", json={"isAdmin": True}).status_code == 403
    assert client.post(f"/api/staff/{me['id']}/reset-password").status_code == 403

    login("Admin")
    listing = client.get("/api/staff").json()
    assert len(listing["accounts"]) == len(config.DEMO_STAFF)
    assert {account["departmentLabel"] for account in listing["accounts"]} >= {"IT", "Student Support", None}


def test_accounts_are_validated(client, login):
    new_account(client, login)
    good = {"name": "Second Person", "email": "second@university.edu", "department": "IT"}
    for change, word in [({"email": "DANA@university.edu"}, "already exists"),
                         ({"email": "not an email"}, "valid email"),
                         ({"department": "Cooking"}, "department"),
                         ({"department": None}, "department"),
                         ({"name": "   "}, "name")]:
        response = client.post("/api/staff", json={**good, **change})
        assert response.status_code == 400 and word in response.json()["error"], (change, response.text)
    made_admin = client.post("/api/staff", json={**good, "isAdmin": True}).json()["account"]
    assert made_admin["isAdmin"] and made_admin["department"] is None       # an admin belongs to no department
    assert client.patch("/api/staff/99999", json={"name": "Nobody"}).status_code == 404


def test_admin_moves_switches_off_and_resets_an_account(client, submit, login):
    submit(PORTAL)
    dana, account = working_account(client, login)
    assert len(dana.get("/api/department/requests").json()["requests"]) == 1          # the IT queue

    moved = client.patch(f"/api/staff/{account['id']}", json={"department": "Finance", "name": "Dana Moved"})
    assert (moved.json()["department"], moved.json()["name"]) == ("Finance", "Dana Moved")
    assert dana.get("/api/department/requests").json()["requests"] == []               # at once, without a new login
    assert dana.get("/api/auth/me").json()["department"] == "Finance"

    off = client.patch(f"/api/staff/{account['id']}", json={"active": False}).json()
    assert not off["active"] and not off["canSignIn"]
    assert dana.get("/api/department/requests").status_code == 401
    assert sign_in(dana, account["email"], OWN_PASSWORD).status_code == 401
    client.patch(f"/api/staff/{account['id']}", json={"active": True})
    assert sign_in(dana, account["email"], OWN_PASSWORD).status_code == 200

    reset = client.post(f"/api/staff/{account['id']}/reset-password").json()
    assert reset["account"]["mustChangePassword"]
    assert dana.get("/api/department/requests").status_code == 401                     # the old sign-in is gone
    assert sign_in(dana, account["email"], OWN_PASSWORD).status_code == 401
    assert sign_in(dana, account["email"], reset["temporaryPassword"]).status_code == 200
    assert dana.get("/api/department/requests").status_code == 403                     # choose a password first


def test_admin_can_not_lock_the_desk_out(client, login):
    me = login("Admin")
    for change in ({"active": False}, {"isAdmin": False, "department": "IT"}):
        refused = client.patch(f"/api/staff/{me['id']}", json=change)
        assert refused.status_code == 400 and "your own" in refused.json()["error"]
    assert client.post(f"/api/staff/{me['id']}/reset-password").status_code == 400
    assert client.patch(f"/api/staff/{me['id']}", json={"name": "Renamed Admin"}).json()["name"] == "Renamed Admin"
    assert client.get("/api/auth/me").json()["isAdmin"]

    # a second admin can take the rights of the first one: one admin always stays
    second, account = working_account(client, login, name="Second Admin", email="second@university.edu")
    client.patch(f"/api/staff/{account['id']}", json={"isAdmin": True})
    assert second.patch(f"/api/staff/{me['id']}", json={"isAdmin": False, "department": "IT"}).status_code == 200
    assert client.get("/api/staff").status_code == 403


# ------------------------------------------------------- who owns a request
def test_who_starts_working_becomes_the_owner(client, submit, login):
    code = submit(PORTAL)["trackingCode"]
    me = login("IT")
    data = client.get("/api/department/requests").json()
    card = data["requests"][0]
    assert card["assigneeId"] is None and data["summary"]["unassigned"] == 1 and data["summary"]["mine"] == 0
    assert [person["name"] for person in data["team"]] == sorted(
        name for name, _, department, _ in config.DEMO_STAFF if department == "IT")

    client.patch(f"/api/department/requests/{card['id']}", json={"status": "In Progress"})
    data = client.get("/api/department/requests").json()
    assert (data["requests"][0]["assigneeId"], data["requests"][0]["assigneeName"]) == (me["id"], me["name"])
    assert data["summary"]["mine"] == 1 and data["summary"]["unassigned"] == 0

    lines = {event["message"]: event for event in history(client, card["id"])}
    assert not lines[f"{me['name']} took the request"]["public"]
    assert lines["IT started working on it"]["actor"] == me["name"]
    # a student sees the department, never the name of a person
    assert me["name"] not in client.get(f"/api/track/{code}").text


def test_answering_a_free_request_takes_it_but_a_note_does_not(client, submit, login):
    submit(PORTAL)
    me = login("IT")
    request_id = queue(client)[0]["id"]
    client.post(f"/api/department/requests/{request_id}/messages", json={"body": "Checked the logs.", "internal": True})
    assert queue(client)[0]["assigneeId"] is None

    client.post(f"/api/department/requests/{request_id}/messages", json={"body": "Please try again now."})
    assert queue(client)[0]["assigneeId"] == me["id"]

    login("IT", 1)                                     # a colleague helps: the owner stays the same
    client.post(f"/api/department/requests/{request_id}/messages", json={"body": "I restarted the service."})
    assert queue(client)[0]["assigneeId"] == me["id"]


def test_request_can_be_given_to_a_colleague(client, submit, login):
    submit(PORTAL)
    me = login("IT")
    colleague, outsider = demo_person("IT", 1), demo_person("Finance")
    with closing(db.connect()) as conn:
        ids = {row["email"]: row["id"] for row in conn.execute("SELECT id, email FROM staff")}
    request_id = queue(client)[0]["id"]

    def assign(staff_id):
        return client.post(f"/api/department/requests/{request_id}/assign", json={"staffId": staff_id})

    given = assign(ids[colleague["email"]])
    assert given.status_code == 200 and given.json()["request"]["assigneeName"] == colleague["name"]
    assert f"Assigned to {colleague['name']}" in [event["message"] for event in history(client, request_id)]

    refused = assign(ids[outsider["email"]])
    assert refused.status_code == 400 and "does not work in the department" in refused.json()["error"]
    assert assign(99999).status_code == 400
    assert queue(client)[0]["assigneeId"] == ids[colleague["email"]]              # nothing changed

    assert assign(None).json()["request"]["assigneeId"] is None                   # free again
    assert assign(me["id"]).json()["request"]["assigneeId"] == me["id"]           # taken by myself

    login("Admin")
    mails = [(mail["recipient"], mail["subject"]) for mail in client.get("/api/notifications").json()]
    told = [recipient for recipient, subject in mails if "was assigned to you" in subject]
    assert told == [colleague["email"]]            # the colleague is told; taking it yourself sends nothing
    assert len(client.get("/api/department/requests").json()["team"]) == len(config.DEMO_STAFF)

    login("Finance")                                   # a request of another department can not be touched
    assert assign(ids[outsider["email"]]).status_code == 404


def test_owner_stays_behind_when_a_request_moves(client, submit, login):
    submit(PORTAL)
    login("IT")
    request_id = queue(client)[0]["id"]
    client.patch(f"/api/department/requests/{request_id}", json={"status": "In Progress"})
    assert queue(client)[0]["assigneeId"] is not None
    client.patch(f"/api/department/requests/{request_id}", json={"department": "Finance"})

    finance = login("Finance")
    assert queue(client)[0]["assigneeId"] is None          # the new department decides who takes it
    client.post(f"/api/department/requests/{request_id}/messages", json={"body": "We are on it."})
    assert queue(client)[0]["assigneeId"] == finance["id"]


def test_switching_off_an_account_frees_its_open_requests(client, submit, login):
    submit(PORTAL)
    submit("The Wi-Fi in the library does not work on my laptop since Monday")
    me = login("IT")
    first, second = [card["id"] for card in queue(client)]
    client.patch(f"/api/department/requests/{first}", json={"status": "In Progress"})
    client.patch(f"/api/department/requests/{second}", json={"status": "Resolved"})

    login("Admin")
    client.patch(f"/api/staff/{me['id']}", json={"active": False})
    cards = {card["id"]: card for card in queue(client)}
    assert cards[first]["assigneeId"] is None                  # does not hang on a person who is gone
    assert cards[second]["assigneeId"] == me["id"]             # finished work keeps its author
    assert any("was switched off" in event["message"] for event in history(client, first))
    assert me["name"] not in [person["name"] for person in client.get("/api/department/requests").json()["team"]]
    refused = client.post(f"/api/department/requests/{first}/assign", json={"staffId": me["id"]})
    assert refused.status_code == 400 and "switched off" in refused.json()["error"]


def test_owner_gets_the_emails_about_the_request(client, submit, login):
    code = submit(PORTAL)["trackingCode"]
    me = login("IT")
    request_id = queue(client)[0]["id"]
    client.post(f"/api/department/requests/{request_id}/messages",
                json={"body": "Which browser do you use?", "then": "wait"})
    client.post(f"/api/track/{code}/messages", json={"body": "Chrome on a laptop."})

    login("Admin")
    told = [mail["recipient"] for mail in client.get("/api/notifications").json()
            if "The student answered" in mail["subject"]]
    assert sorted(told) == sorted([me["email"], "it@example.com"])      # the owner and the shared mailbox


def test_analytics_show_the_work_of_every_person(client, submit, login):
    submit(PORTAL)
    submit("The Wi-Fi in the library does not work on my laptop since Monday")
    me = login("IT")
    first, second = [card["id"] for card in queue(client)]
    client.post(f"/api/department/requests/{first}/messages", json={"body": "Done.", "then": "resolve"})
    client.patch(f"/api/department/requests/{second}", json={"status": "In Progress"})

    people = client.get("/api/analytics?days=7").json()["resolution"]["byStaff"]
    assert people == [{"name": me["name"], "department": "IT", "open": 1, "resolved": 1,
                       "averageHours": 0.0, "withinSla": 1.0, "averageRating": None, "ratings": 0}]
    assert client.get("/api/analytics?days=7").json()["totals"]["unassignedOpen"] == 0
    login("Finance")
    assert client.get("/api/analytics?days=7").json()["resolution"]["byStaff"] == []
