"""The request queue of the desk: pages, filters, order and counts are made by the server.

Defects D-05 and D-06 of docs/defect-log.md: the dashboard downloaded every request of the
department every 20 seconds, and the server read only the 1000 newest, so older open requests
disappeared from the queue and from its numbers."""

from contextlib import closing
from datetime import timedelta

from app import config, db
from tests.conftest import queue

PORTAL = "I can't log in to the student portal, the password reset link does not work"


def clone(template_code: str, count: int, **changes) -> list[str]:
    """Copies of a request made straight in the database (thousands in a second), each with its
    own ID and a creation time one minute after the one before. Returns their IDs."""
    with closing(db.connect()) as conn:
        row = dict(conn.execute("SELECT * FROM requests WHERE tracking_code = ?", (template_code,)).fetchone())
        start = db.from_iso(row["created_at"])
        del row["id"]
        codes = []
        for n in range(count):
            copy = {**row, "created_at": db.to_iso(start + timedelta(minutes=n + 1)), **changes,
                    "tracking_code": f"HD-{n:05d}-COPYS"}
            conn.execute(f"INSERT INTO requests ({', '.join(copy)}) VALUES ({', '.join('?' * len(copy))})",
                         list(copy.values()))
            codes.append(copy["tracking_code"])
        conn.commit()
    return codes


def page(client, **params) -> dict:
    response = client.get("/api/department/requests", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def codes(data: dict) -> list[str]:
    return [card["trackingCode"] for card in data["requests"]]


def change(code: str, **values) -> None:
    with closing(db.connect()) as conn:
        conn.execute(f"UPDATE requests SET {', '.join(f'{key} = ?' for key in values)} WHERE tracking_code = ?",
                     [*values.values(), code])
        conn.commit()


# ------------------------------------------------------------------- defects
def test_d05_the_queue_comes_in_pages_of_25(client, submit, login):
    clone(submit(PORTAL)["trackingCode"], 59)
    login("Admin")
    first = client.get("/api/department/requests")
    data = first.json()
    assert (data["total"], data["page"], data["pages"], data["pageSize"]) == (60, 1, 3, config.QUEUE_PAGE_SIZE)
    assert len(data["requests"]) == 25
    assert len(first.content) < 50_000                       # was 289 KB for the 250 demo requests
    seen = codes(data) + codes(page(client, page=2)) + codes(page(client, page=3))
    assert len(seen) == len(set(seen)) == 60                  # every request once, none lost between pages
    assert page(client, page=99)["page"] == 3                  # past the end: the last page


def test_d06_old_open_requests_are_not_cut_off_after_1000(client, submit, login):
    oldest = submit(PORTAL)["trackingCode"]
    clone(oldest, 1000, status="Resolved", resolved_at=db.to_iso(db.utcnow()))   # 1000 newer, all done
    login("IT")
    data = page(client, status="active")
    assert codes(data) == [oldest]                             # the only open request is still in the queue
    assert data["summary"]["open"] == 1 and data["summary"]["resolved"] == 1000
    assert data["counts"]["all"] == 1001 and data["total"] == 1


# ------------------------------------------------------------------- filters
def test_status_filters_and_their_counts(client, submit, login):
    first = submit(PORTAL)["trackingCode"]
    working, waiting, done, unclear = clone(first, 4)
    change(working, status="In Progress")
    change(waiting, status=config.WAITING, waiting_since=db.to_iso(db.utcnow()))
    change(done, status="Resolved", resolved_at=db.to_iso(db.utcnow()))
    change(unclear, unclear=1)
    login("IT")
    data = page(client, status="active")
    assert data["counts"] == {"active": 4, "mine": 0, "free": 4, "replied": 0, "urgent": 0, "overdue": 0,
                              "review": 0, "unclear": 1, "new": 2, "progress": 1, "waiting": 1,
                              "resolved": 1, "all": 5}
    assert sorted(codes(data)) == sorted([first, working, waiting, unclear])
    assert codes(page(client, status="new", order="oldest")) == [first, unclear]
    assert codes(page(client, status="progress")) == [working]
    assert codes(page(client, status="waiting")) == [waiting]
    assert codes(page(client, status="unclear")) == [unclear]
    assert codes(page(client, status="resolved")) == [done]
    assert page(client, status="resolved", priority="Low")["counts"]["all"] == 5      # counts ignore other filters


def test_priority_owner_and_search(client, submit, login):
    first = submit(PORTAL)["trackingCode"]
    urgent, mine = clone(first, 2)
    change(urgent, priority="Urgent", name="Dana Bekova", student_email="dana@university.edu",
           problem="The exam system shows an error")
    me = login("IT")
    change(mine, assignee_id=me["id"])
    assert codes(page(client, priority="Urgent")) == [urgent]
    assert codes(page(client, owner="mine")) == [mine]
    assert sorted(codes(page(client, owner="free"))) == sorted([first, urgent])
    for query in ("dana bekova", "DANA@university", "exam system", urgent.lower()):
        assert codes(page(client, q=query)) == [urgent], query
    card = page(client, q=urgent)["requests"][0]
    assert codes(page(client, q=f"#{card['id']}")) == [urgent]
    assert page(client, q="nothing like this")["requests"] == []


def test_the_admin_filters_by_department_and_staff_see_only_their_own(client, submit, login):
    portal = submit(PORTAL)["trackingCode"]
    stipend = submit("Не пришла стипендия в этом месяце, хотя у всех уже есть")["trackingCode"]
    login("Admin")
    assert sorted(codes(page(client))) == sorted([portal, stipend])
    assert codes(page(client, department="Finance")) == [stipend]
    login("IT")
    assert codes(page(client, department="Finance")) == [portal]       # a department sees only its own queue
    assert page(client, department="Finance")["counts"]["all"] == 1


def test_the_views_of_daily_work(client, submit, login):
    """The counters above the queue: mine, nobody's, the student replied, urgent, overdue, the AI
    was not sure. Each opens its own list; a resolved request is in none of them."""
    first = submit(PORTAL)["trackingCode"]
    mine, urgent, late, unsure, replied, done = clone(first, 6)
    me = login("IT")
    change(mine, assignee_id=me["id"])
    change(urgent, priority="Urgent")
    change(late, due_at=db.to_iso(db.utcnow() - timedelta(hours=1)))
    change(unsure, needs_review=1)
    change(done, status="Resolved", resolved_at=db.to_iso(db.utcnow()), priority="Urgent", needs_review=1)
    replied_id = page(client, q=replied)["requests"][0]["id"]
    with closing(db.connect()) as conn:
        conn.execute("INSERT INTO messages (request_id, author, author_name, body, internal, created_at) "
                     "VALUES (?, 'student', 'Test Student', 'Any news?', 0, ?)", (replied_id, db.to_iso(db.utcnow())))
        conn.commit()
    assert codes(page(client, status="mine")) == [mine]
    assert mine not in codes(page(client, status="free")) and len(codes(page(client, status="free"))) == 5
    assert codes(page(client, status="replied")) == [replied]
    assert codes(page(client, status="urgent")) == [urgent]
    assert codes(page(client, status="overdue")) == [late]
    assert codes(page(client, status="review")) == [unsure]
    counts = page(client)["counts"]
    assert (counts["mine"], counts["free"], counts["replied"], counts["urgent"], counts["overdue"],
            counts["review"]) == (1, 5, 1, 1, 1, 1)


# --------------------------------------------------------------------- order
def test_orders(client, submit, login):
    first = submit(PORTAL)["trackingCode"]
    medium, urgent, waiting, done = clone(first, 4)
    now = db.utcnow()
    change(first, priority="High", due_at=db.to_iso(now + timedelta(hours=5)))
    change(medium, priority="Medium", due_at=db.to_iso(now + timedelta(hours=2)))
    change(urgent, priority="Urgent", due_at=db.to_iso(now + timedelta(hours=3)))
    change(waiting, priority="Urgent", status=config.WAITING, waiting_since=db.to_iso(now),
           due_at=db.to_iso(now + timedelta(hours=1)))
    change(done, status="Resolved", resolved_at=db.to_iso(now))
    login("IT")
    assert codes(page(client, order="newest")) == [done, waiting, urgent, medium, first]
    assert codes(page(client, order="oldest")) == [first, medium, urgent, waiting, done]
    # open first, the ones waiting for the student lower, then by priority; resolved last
    assert codes(page(client, order="urgent")) == [urgent, first, medium, waiting, done]
    # running deadlines first, then the stopped clocks, resolved last
    assert codes(page(client, order="deadline")) == [medium, urgent, first, waiting, done]


def test_a_student_who_wrote_last_comes_first_among_equals(client, submit, login):
    first = submit(PORTAL)["trackingCode"]
    (answered,) = clone(first, 1)
    login("IT")
    request_id = page(client, q=answered)["requests"][0]["id"]
    with closing(db.connect()) as conn:
        conn.execute("INSERT INTO messages (request_id, author, author_name, body, internal, created_at) "
                     "VALUES (?, 'student', 'Test Student', 'Any news?', 0, ?)", (request_id, db.to_iso(db.utcnow())))
        conn.commit()
    data = page(client, order="urgent")
    assert codes(data) == [answered, first] and data["summary"]["awaitingStaff"] == 1


def test_unknown_values_mean_the_defaults(client, submit, login):
    code = submit(PORTAL)["trackingCode"]
    login("IT")
    data = page(client, status="everything", order="random", owner="theirs", priority="Huge")
    assert codes(data) == [code] and queue(client)[0]["trackingCode"] == code
