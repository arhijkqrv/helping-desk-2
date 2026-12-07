"""The System check page (Sprint 7): the step-by-step examples (app/examples.py) and the automatic
end-to-end check with training defects (app/system_check.py)."""

import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone

import pytest

from app import attachments, config, db, examples, services, system_check
from scripts import seed_demo
from tests.conftest import demo_person, queue

KEYS = list(examples.EXAMPLES)
WITH_FILE = [key for key, example in examples.EXAMPLES.items() if example.file]
# training defect -> the stage and the check that find it first
FOUND_BY = {
    "department": ("routing", "department"),
    "note": ("conversation", "note_hidden"),
    "clock": ("conversation", "clock_stopped"),
    "answer": ("conversation", "answer"),
    "id": ("feedback", "id_after_reopening"),
}


def example_on_page(client, key: str) -> dict:
    return next(item for item in client.get("/api/check").json()["examples"] if item["key"] == key)


def press_next(client, key: str, behind: int) -> dict:
    """The "Next step" button, on a page that has seen `behind` steps."""
    response = client.post(f"/api/check/examples/{key}/next", json={"behind": behind})
    assert response.status_code == 200, response.text
    return response.json()


def play(client, key: str, until: int | None = None) -> dict:
    """Press "Next step" until `until` steps (or all of them) have happened."""
    view = example_on_page(client, key)
    while view["behind"] < (until or len(view["steps"])):
        view = press_next(client, key, view["behind"])
    return view


def states(view: dict) -> dict[str, str]:
    return {step["key"]: step["state"] for step in view["steps"]}


def wrong_lines(view: dict) -> list[str]:
    return [line["key"] for line in view["request"]["sides"] if not line["ok"]]


def stored_files() -> list:
    """The names of the stored files: in data/attachments, or in the database on Turso."""
    if attachments.in_database():
        with closing(db.connect()) as conn:
            return sorted(row[0] for row in conn.execute("SELECT DISTINCT stored FROM file_parts"))
    return sorted(path.name for path in attachments.folder().iterdir()) if attachments.folder().is_dir() else []


def everything(conn) -> dict[str, list]:
    """Every row of every table: whatever the check changed in the real database would show."""
    tables = [row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    return {table: [tuple(row) for row in conn.execute(f"SELECT * FROM {table}")] for table in tables}


# ---------------------------------------------------------------- who opens the page
def test_only_an_admin_of_a_demo_site_opens_the_page(client, login, monkeypatch):
    addresses = [("GET", "/api/check", None), ("POST", "/api/check/examples/water/next", {"behind": 0}),
                 ("POST", "/api/check/examples/water/start-again", None), ("POST", "/api/check/run", {})]

    def answers() -> set[int]:
        return {client.request(method, address, json=body).status_code for method, address, body in addresses}

    assert answers() == {401}
    login("IT")
    assert answers() == {403}
    assert login("Admin") and client.get("/api/auth/me").json()["demoMode"] is True      # "System check" in the menu
    assert answers() == {200}
    monkeypatch.setattr(config, "DEMO_MODE", False)           # a published site does not have the page
    assert answers() == {404}


def test_unknown_examples_and_defects_do_not_exist(client, login):
    login("Admin")
    assert client.post("/api/check/examples/nothing/next", json={"behind": 0}).status_code == 404
    assert client.post("/api/check/examples/nothing/start-again").status_code == 404
    assert client.post("/api/check/run", json={"defect": "nothing"}).status_code == 404
    assert client.post("/api/check/examples/water/next", json={"behind": -1}).status_code == 400


# --------------------------------------------------------- US7-1: one request, step by step
@pytest.mark.parametrize("key", KEYS)
def test_an_example_goes_all_the_way_with_one_id(client, login, key):
    example = examples.EXAMPLES[key]
    login("Admin")
    view = example_on_page(client, key)
    assert view["behind"] == 0 and view["request"] is None and set(states(view).values()) == {"todo"}

    # sending, the AI and the first department happen at once; every other step one by one
    view = press_next(client, key, 0)
    assert view["behind"] == 3
    code, number = view["request"]["trackingCode"], view["request"]["id"]
    statuses = {}
    while view["behind"] < len(view["steps"]):
        step = view["steps"][view["behind"]]["key"]
        before = view["behind"]
        view = press_next(client, key, before)
        assert view["behind"] == before + 1, step
        assert (view["request"]["trackingCode"], view["request"]["id"]) == (code, number), step
        assert wrong_lines(view) == [], step
        statuses[step] = view["request"]["status"]

    statuses.pop("moved", None)
    assert statuses == {"asked": config.WAITING, "answered": "In Progress", "solved": "Resolved",
                        "reopened": "In Progress", "solved_again": "Resolved", "rated": "Resolved"}
    assert set(states(view).values()) == {"done"}
    request = view["request"]
    assert (request["department"], request["category"]) == (example.category, example.category)
    assert (request["rating"], request["ratingComment"], request["reopenedCount"]) == (5, example.comment, 1)
    assert request["isDemo"] and not request["overdue"] and request["noteCount"] == 1
    assert press_next(client, key, view["behind"]) == view                  # after the last step nothing happens

    # it is the same request for everybody else: in the queue of its department ...
    login(example.category)
    assert [card["id"] for card in queue(client)] == [number]
    # ... and on the pages of the demo student, who does not see the internal note
    name, email, password = next(person for person in config.DEMO_STUDENTS if person[1] == example.student)
    assert client.post("/api/student/login", json={"email": email, "password": password}).status_code == 200
    assert [line["trackingCode"] for line in client.get("/api/student/requests").json()] == [code]
    seen = client.get(f"/api/track/{code}").json()
    bodies = [message["body"] for message in seen["messages"]]
    assert (seen["name"], seen["subject"], seen["problem"]) == (name, example.subject, example.problem)
    assert example.question in bodies and example.note not in bodies
    if example.file:
        file = next(message["file"] for message in seen["messages"] if "file" in message)
        assert file["name"] == example.file[1]
        assert client.get(file["url"]).content == (examples.FILES / example.file[0]).read_bytes()

    with closing(db.connect()) as conn:                                     # demo data sends no email
        assert conn.execute("SELECT COUNT(*) FROM notifications").fetchone()[0] == 0


def test_the_examples_show_three_languages_and_both_roads(client, login):
    """Three examples go straight to their departments; in one the AI is not sure and a person
    of Student Support sends the request on."""
    login("Admin")
    views = {view["key"]: view for view in client.get("/api/check").json()["examples"]}
    assert {view["language"] for view in views.values()} == set(config.LANGUAGES.values())
    assert [key for key, view in views.items() if view["manualCheck"]] == ["rehearsal"]

    for key in ("water", "scholarship", "portal"):
        request = press_next(client, key, 0)["request"]
        assert request["department"] == examples.EXAMPLES[key].category and not request["needsReview"]
        assert request["languageLabel"] == views[key]["language"]
    waiting = press_next(client, "rehearsal", 0)
    assert list(states(waiting))[2:4] == ["review", "moved"] and wrong_lines(waiting) == []
    assert waiting["request"]["department"] == "Other" and waiting["request"]["needsReview"]
    assert waiting["request"]["ai"]["confidence"] < waiting["request"]["threshold"]
    moved = press_next(client, "rehearsal", 3)
    assert moved["request"]["department"] == "Student Affairs" and not moved["request"]["needsReview"]
    assert len(queue(client)) == 4                    # one request for every example, no copies


def test_a_button_pressed_twice_makes_one_step(client, login):
    admin = login("Admin")
    play(client, "portal", until=3)
    press_next(client, "portal", 3)
    view = press_next(client, "portal", 3)            # the second press still thinks it is step 4
    assert view["behind"] == 4 and len(view["request"]["messages"]) == 2       # the note and the question

    def press(_) -> None:                             # two presses at the very same moment
        with closing(db.connect()) as conn:
            examples.next_step(conn, "portal", 4, admin)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(press, range(4)))
    view = example_on_page(client, "portal")
    assert view["behind"] == 5 and len(view["request"]["messages"]) == 4       # one answer and its file


def test_a_step_made_by_hand_counts_too(client, login):
    """The story follows the request itself: what was done on the real pages is not repeated."""
    login("Admin")
    view = play(client, "scholarship", until=3)
    messages = f"/api/department/requests/{view['request']['id']}/messages"
    client.post(messages, json={"body": "Which card do you use?", "then": "wait"})

    view = press_next(client, "scholarship", 3)       # the page has not seen the question yet: it only shows it
    assert view["behind"] == 4 and [m["body"] for m in view["request"]["messages"]] == ["Which card do you use?"]
    client.post(messages, json={"body": "We have found it ourselves.", "then": "resolve"})
    view = example_on_page(client, "scholarship")
    assert view["behind"] == 6 and states(view)["answered"] == "skipped" and wrong_lines(view) == []
    view = press_next(client, "scholarship", 6)
    assert states(view)["reopened"] == "done" and view["request"]["status"] == "In Progress"
    # a person who solved it without any message: the rest of the story still works
    client.patch(f"/api/department/requests/{view['request']['id']}", json={"status": "Resolved"})
    assert play(client, "scholarship")["request"]["rating"] == 5


def test_the_page_shows_when_something_does_not_match(client, login):
    """The lines of the two sides are compared, not just printed."""
    login("Admin")
    view = play(client, "water", until=4)
    number = view["request"]["id"]
    assert [line["key"] for line in view["request"]["sides"]] == ["id", "subject", "department", "status", "messages"]
    assert wrong_lines(view) == [] and view["request"]["sides"][4]["notes"] == 1

    def after(query: str, *values) -> list[str]:
        with closing(db.connect()) as conn:
            row = tuple(conn.execute("SELECT tracking_code, problem, department FROM requests WHERE id = ?",
                                     (number,)).fetchone())
            conn.execute(query, (*values, number))
            conn.commit()
            wrong = wrong_lines(example_on_page(client, "water"))
            conn.execute("UPDATE requests SET tracking_code = ?, problem = ?, department = ? WHERE id = ?",
                         (*row, number))
            conn.commit()
        return wrong

    assert after("UPDATE requests SET problem = ? WHERE id = ?", "Another text") == ["subject"]
    assert "id" in after("UPDATE requests SET tracking_code = ? WHERE id = ?", "HD-AAAAA-AAAAA")
    assert "department" in after("UPDATE requests SET department = ? WHERE id = ?", "IT")
    assert wrong_lines(example_on_page(client, "water")) == []
    with closing(db.connect()) as conn:               # the internal note becomes visible to the student
        conn.execute("UPDATE messages SET internal = 0 WHERE request_id = ?", (number,))
        conn.commit()
    assert wrong_lines(example_on_page(client, "water")) == ["messages"]


def test_start_again_removes_only_the_request_of_the_example(client, login, submit):
    real = submit("I lost my student ID card, how do I get a new one?")["trackingCode"]
    login("Admin")
    files_before = stored_files()
    other = play(client, "portal", until=5)["request"]["trackingCode"]
    first = play(client, "water")["request"]["trackingCode"]
    assert len(stored_files()) == len(files_before) + 2

    view = client.post("/api/check/examples/water/start-again").json()
    assert view["behind"] == 0 and view["request"] is None
    assert {card["trackingCode"] for card in queue(client)} == {real, other}
    assert len(stored_files()) == len(files_before) + 1
    assert client.post("/api/check/examples/water/start-again").status_code == 200       # nothing to remove: fine

    assert play(client, "water", until=3)["request"]["trackingCode"] != first            # a new request, a new ID
    with closing(db.connect()) as conn:               # python -m scripts.seed_demo --reset removes them with the files
        assert seed_demo.clear_demo(conn) == 2
    assert stored_files() == files_before
    assert [card["trackingCode"] for card in queue(client)] == [real]


def test_an_example_without_its_student_says_so(client, login):
    login("Admin")
    with closing(db.connect()) as conn:
        conn.execute("UPDATE students SET active = 0 WHERE email = ?", (examples.EXAMPLES["water"].student,))
        conn.commit()
    refused = client.post("/api/check/examples/water/next", json={"behind": 0}, headers={"X-Language": "ru"})
    assert refused.status_code == 400 and refused.json()["error"].startswith("Демо-студента этого примера нет")
    assert example_on_page(client, "water")["behind"] == 0 and queue(client) == []


def test_the_admin_steps_in_when_a_department_has_nobody(client, login):
    login("Admin")
    with closing(db.connect()) as conn:
        conn.execute("UPDATE staff SET active = 0 WHERE department = 'IT'")
        conn.commit()
    request = play(client, "portal")["request"]
    assert request["assigneeName"] == demo_person("Admin")["name"] and request["rating"] == 5


# ------------------------------------------------ US7-2 and US7-3: the automatic check
def test_the_check_passes_and_does_not_touch_the_site(client, login, submit):
    submit("I can't log in to the student portal, the password reset link does not work")
    login("Admin")
    play(client, "water", until=5)                    # a request with a file
    files_before = stored_files()
    with closing(db.connect()) as conn:
        before = everything(conn)
        result = client.post("/api/check/run", json={}).json()
        assert everything(conn) == before
    assert stored_files() == files_before             # its own file is removed

    assert result["failed"] == [] and result["requests"] == 6 and result["severity"] is None
    assert [stage["key"] for stage in result["stages"]] == list(system_check.STAGES)
    assert all(stage["passed"] == stage["total"] > 0 for stage in result["stages"])
    assert result["total"] == len(result["results"]) == sum(stage["total"] for stage in result["stages"])
    assert result["total"] > 150 and all(result["results"].values())


def test_the_check_covers_three_languages_every_topic_and_a_manual_check():
    cases = system_check.CASES.values()
    assert {case.language for case in cases} == set(config.LANGUAGES)
    assert {case.category for case in cases} == set(config.CATEGORIES) - {"Other"}
    checked = {line.split(":", 1)[1] for line in system_check.run()["results"]}
    assert {"routing:to_manual_check", "reading:category"} <= checked


@pytest.mark.parametrize("defect", list(system_check.DEFECTS))
def test_the_check_finds_a_training_defect_and_confirms_the_fix(client, login, defect):
    login("Admin")
    files_before = stored_files()
    with closing(db.connect()) as conn:
        before = everything(conn)
        found = client.post("/api/check/run", json={"defect": defect}).json()
        assert everything(conn) == before and stored_files() == files_before

    # US7-2: the wrong behaviour is found at its stage, with what was expected and what happened
    first = found["failed"][0]
    assert (first["stage"], first["check"]) == FOUND_BY[defect]
    assert first["expected"] != first["actual"] and first["subject"] and found["severity"] in ("P0", "P1", "P2", "P3")
    earlier = system_check.STAGES[:system_check.STAGES.index(first["stage"])]
    assert all(stage["passed"] == stage["total"] for stage in found["stages"] if stage["key"] in earlier)

    # US7-3: the same checks run again; what failed passes now, what passed before still passes
    fixed = client.post("/api/check/run", json={}).json()
    assert fixed["failed"] == [] and set(fixed["results"]) == set(found["results"])
    assert sum(not passed for passed in found["results"].values()) == len(found["failed"])


def test_a_real_defect_is_found_too(client, login, monkeypatch):
    """Not only the training defects: here the code of the site itself is broken."""
    login("Admin")
    reopen = services.reopen_request

    def broken(conn, row, *args, **kwargs):
        raise KeyError("no such column")

    monkeypatch.setattr(services, "reopen_request", broken)
    result = client.post("/api/check/run", json={}).json()
    stopped = [line for line in result["failed"] if line["check"] == "no_error"]
    assert len(stopped) == result["requests"] and {line["stage"] for line in stopped} == {"feedback"}
    assert "KeyError" in stopped[0]["actual"] and result["defect"] is None
    assert not [line for line in result["failed"] if line["stage"] in ("sending", "reading", "routing", "tracking")]

    def forgets_the_status(conn, row, *args, **kwargs):
        row, notices = reopen(conn, row, *args, **kwargs)
        conn.execute("UPDATE requests SET status = 'Resolved' WHERE id = ?", (row["id"],))
        return services.get_request(conn, row["id"]), notices

    monkeypatch.setattr(services, "reopen_request", forgets_the_status)
    result = client.post("/api/check/run", json={}).json()
    assert {(line["stage"], line["check"]) for line in result["failed"]} >= {("feedback", "reopened")}


def test_the_check_does_not_depend_on_the_day_or_the_settings(client, login, monkeypatch):
    """Saturday night, office hours, other routing rules and the strictest threshold."""
    login("Admin")
    rules = client.get("/api/routing").json()
    body = {"rules": {rule["category"]: rule["department"] for rule in rules["rules"]},
            "labels": {item["name"]: item["label"] for item in rules["departments"]},
            "triageDepartment": "Academic", "threshold": config.THRESHOLD_RANGE[1]}
    body["rules"].update({"IT": "Other", "Finance": "Student Affairs"})
    assert client.put("/api/routing", json=body).status_code == 200

    monkeypatch.setattr(config, "WORKING_DAYS", {0, 1, 2, 3, 4})
    monkeypatch.setattr(config, "WORK_HOURS", (9.0, 18.0))
    monkeypatch.setattr(config, "SLA_HOURS", config.sla_hours(9.0))
    monkeypatch.setattr(db, "utcnow", lambda: datetime(2026, 12, 5, 20, 30, tzinfo=timezone.utc))
    assert system_check.run()["failed"] == []
    for defect, (stage, check) in FOUND_BY.items():
        first = system_check.run(defect)["failed"][0]
        assert (first["stage"], first["check"]) == (stage, check)
    play(client, "portal")
    assert wrong_lines(example_on_page(client, "portal")) == []

    monkeypatch.setattr(config, "WORKING_DAYS", set())               # no working days at all: every hour counts
    assert system_check.run()["failed"] == []


def test_the_real_defects_come_from_the_defect_log(client, login, monkeypatch, tmp_path):
    """Every defect has a row in the summary table and a section below. The template for a new
    defect at the end of the file is not a defect."""
    text = system_check.DEFECT_LOG.read_text(encoding="utf-8").split("```")[0]
    login("Admin")
    shown = client.get("/api/check").json()["realDefects"]
    assert shown["found"] == shown["fixed"] == len(re.findall(r"^### D-\d+", text, flags=re.MULTILINE)) > 0
    monkeypatch.setattr(system_check, "DEFECT_LOG", tmp_path / "no-such-file.md")
    assert client.get("/api/check").json()["realDefects"] is None


def test_the_page_has_a_text_for_every_step_stage_check_and_defect():
    """The server sends keys, public/system-check.js turns them into sentences: a new key
    without a sentence would leave a hole on the page."""
    script = (config.PUBLIC_DIR / "system-check.js").read_text(encoding="utf-8")

    def keys(name: str) -> set[str]:
        block = re.search(rf"const {name} = \{{\n(.*?)\n\}};", script, flags=re.DOTALL).group(1)
        return set(re.findall(r"^  (\w+): ", block, flags=re.MULTILINE))

    assert keys("STEP_TITLES") == {*examples.STEPS, *examples.REVIEW_STEPS}
    assert keys("DEFECT_NAMES") == set(system_check.DEFECTS) == set(FOUND_BY)
    assert keys("STAGE_NAMES") == set(system_check.STAGES)
    used = {line.rsplit(":", 1)[1] for line in system_check.run()["results"]}
    assert keys("CHECKS") == used | {"no_error"}
    assert "const AT_ONCE = 3;" in script and len(set(examples.STEPS[:3]) | {"review"}) == 4
