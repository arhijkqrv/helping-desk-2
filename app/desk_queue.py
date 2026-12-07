"""The request queue of the dashboard: which requests one page shows, in which order, and the numbers.

The server filters, orders and counts every request of the department and sends one page of
QUEUE_PAGE_SIZE requests. Before, the browser downloaded the 1000 newest requests every 20 seconds
and worked them out itself: the page grew heavy, and older open requests fell out of the queue and
out of its numbers (defects D-05 and D-06 in docs/defect-log.md).

Like app/analytics.py, everything is plain Python over the rows, easy to read and to check by hand."""

import math
import sqlite3
from datetime import datetime

from app import accounts, config, db, services

# Urgent = 0 ... Low = 3: the most urgent first
PRIORITY_RANK = {name: rank for rank, name in enumerate(reversed(config.PRIORITIES))}

ORDERS = ("urgent", "newest", "oldest", "deadline")
OWNERS = ("", "mine", "free")          # anybody | the signed-in person | nobody yet


def status_filters(staff_id: int, awaiting, now: datetime) -> dict:
    """The "Status" menu of the dashboard and the counters above the queue: what each choice
    keeps. The first ones are the views of daily work, the last ones plain statuses. Their
    numbers count the whole queue of the department, whatever the other filters are."""
    still_open = lambda row: row["status"] != "Resolved"
    return {
        "active": still_open,
        "mine": lambda row: still_open(row) and row["assignee_id"] == staff_id,
        "free": lambda row: still_open(row) and row["assignee_id"] is None,
        "replied": awaiting,                                             # the student wrote last
        "urgent": lambda row: still_open(row) and row["priority"] == "Urgent",
        "overdue": lambda row: still_open(row) and services.is_overdue(row, now),
        "review": lambda row: still_open(row) and bool(row["needs_review"]),   # the AI was not sure
        "unclear": lambda row: still_open(row) and bool(row["unclear"]),
        "new": lambda row: row["status"] == "New",
        "progress": lambda row: row["status"] == "In Progress",
        "waiting": lambda row: row["status"] == config.WAITING,
        "resolved": lambda row: row["status"] == "Resolved",
        "all": lambda row: True,
    }


def matches(row: sqlite3.Row, query: str) -> bool:
    """The search box: name, email, subject, text, details, the student's explanation, the ID or #number."""
    values = (row["name"], row["student_email"], row["subject"], row["problem"], row["details"],
              row["clarification"], row["tracking_code"], f"#{row['id']}")
    return any(query in (value or "").lower() for value in values)


def ordered(rows: list[sqlite3.Row], order: str, awaiting) -> list[sqlite3.Row]:
    """The four orders of the "Order" menu. `awaiting(row)`: the student wrote last."""
    if order in ("newest", "oldest"):
        return sorted(rows, key=lambda row: (row["created_at"], row["id"]), reverse=order == "newest")
    done = sorted((row for row in rows if row["status"] == "Resolved"),
                  key=lambda row: row["resolved_at"] or "", reverse=True)      # resolved last, newest first
    running = [row for row in rows if row["status"] != "Resolved"]
    waiting = lambda row: row["status"] == config.WAITING                      # the deadline clock is stopped
    if order == "deadline":
        # running deadlines first, then the requests waiting for the student
        return sorted(running, key=lambda row: (waiting(row), row["due_at"])) + done
    # "urgent", the usual order of work: the ones waiting for the student lower; then the most
    # urgent, then the ones a student answered, then the nearest deadline
    return sorted(running, key=lambda row: (waiting(row), PRIORITY_RANK[row["priority"]],
                                            not awaiting(row), row["due_at"])) + done


def summary(rows: list[sqlite3.Row], staff_id: int, awaiting, now: datetime) -> dict:
    """The tiles at the top of the dashboard, over the whole queue of the department."""
    open_rows = [row for row in rows if row["status"] != "Resolved"]
    return {
        "open": len(open_rows),
        "mine": sum(row["assignee_id"] == staff_id for row in open_rows),
        "unassigned": sum(row["assignee_id"] is None for row in open_rows),
        "new": sum(row["status"] == "New" for row in rows),
        "inProgress": sum(row["status"] == "In Progress" for row in rows),
        "waiting": sum(row["status"] == config.WAITING for row in rows),
        "resolved": len(rows) - len(open_rows),
        "urgent": sum(row["priority"] == "Urgent" for row in open_rows),
        "overdue": sum(services.is_overdue(row, now) for row in open_rows),
        "needsReview": sum(bool(row["needs_review"]) for row in open_rows),
        "unclear": sum(bool(row["unclear"]) for row in open_rows),
        "awaitingStaff": sum(awaiting(row) for row in open_rows),
    }


def build(conn: sqlite3.Connection, staff: dict, *, status: str = "all", order: str = "newest",
          priority: str = "", owner: str = "", department: str = "", search: str = "", page: int = 1) -> dict:
    """One page of the queue. An unknown value of a menu means its default; a department member
    always sees only the department's own requests, whatever `department` says."""
    order = order if order in ORDERS else "newest"
    owner = owner if owner in OWNERS else ""
    priority = priority if priority in config.PRIORITIES else ""
    if staff["isAdmin"]:
        rows = conn.execute("SELECT * FROM requests ORDER BY id DESC").fetchall()
        department = department if department in config.DEPARTMENTS else ""
    else:
        rows = conn.execute("SELECT * FROM requests WHERE department = ? ORDER BY id DESC",
                            (staff["department"],)).fetchall()
        department = ""

    now = db.utcnow()
    stats = services.message_stats(conn)
    awaiting = lambda row: stats.get(row["id"], {}).get("last") == "student" and row["status"] != "Resolved"
    filters = status_filters(staff["id"], awaiting, now)
    status = status if status in filters else "all"
    query = search.strip().lower()
    keep = filters[status]
    chosen = [row for row in rows
              if keep(row)
              and (not priority or row["priority"] == priority)
              and (owner != "mine" or row["assignee_id"] == staff["id"])
              and (owner != "free" or row["assignee_id"] is None)
              and (not department or row["department"] == department)
              and (not query or matches(row, query))]
    chosen = ordered(chosen, order, awaiting)

    size = config.QUEUE_PAGE_SIZE
    pages = max(1, math.ceil(len(chosen) / size))
    page = min(max(page, 1), pages)                 # past the end (the last request was just closed): the last page
    names = services.staff_names(conn)
    team = accounts.team(conn, None if staff["isAdmin"] else staff["department"])   # who a request can be given to
    return {
        "department": staff["department"],
        "isAdmin": staff["isAdmin"],
        "team": [{"id": person["id"], "name": person["name"], "department": person["department"],
                  "isAdmin": bool(person["is_admin"])} for person in team],
        "summary": summary(rows, staff["id"], awaiting, now),
        "counts": {key: sum(1 for row in rows if kept(row)) for key, kept in filters.items()},
        "total": len(chosen),
        "page": page,
        "pages": pages,
        "pageSize": size,
        "requests": [services.staff_view(row, now, stats.get(row["id"]), names)
                     for row in chosen[(page - 1) * size:page * size]],
    }
