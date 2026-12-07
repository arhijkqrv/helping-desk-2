"""Numbers for the analytics page.

All figures are computed in plain Python from the rows of the chosen period,
which keeps the formulas easy to read and to check by hand.
"""

import sqlite3
from collections import Counter
from datetime import datetime, timedelta
from statistics import median

from app import config, db, routing


def hours_between(start: str, end: str) -> float:
    return (db.from_iso(end) - db.from_iso(start)).total_seconds() / 3600


def share(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


def average(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def counted(rows: list[sqlite3.Row], column: str, order: list[str]) -> list[dict]:
    """[{label, count}] in a fixed order, including labels with zero requests."""
    counts = Counter(row[column] for row in rows)
    return [{"label": label, "count": counts.get(label, 0)} for label in order]


def build(conn: sqlite3.Connection, days: int, department: str | None,
          now: datetime | None = None) -> dict:
    """Analytics for the last `days` days; `department` limits it to one unit."""
    now = now or db.utcnow()
    since = now - timedelta(days=days)
    query, params = "SELECT * FROM requests WHERE created_at >= ?", [db.to_iso(since)]
    if department:
        query += " AND department = ?"
        params.append(department)
    every_row = conn.execute(query, params).fetchall()
    # A description that nobody could understand (app/ai/quality.py) says nothing about categories,
    # deadlines or the AI, so such requests are only counted, apart from all other figures.
    unclear = [r for r in every_row if r["unclear"]]
    rows = [r for r in every_row if not r["unclear"]]

    open_rows = [r for r in rows if r["status"] != "Resolved"]
    resolved = [r for r in rows if r["status"] == "Resolved" and r["resolved_at"]]
    # the clock is stopped while we wait for the student, so those requests are not overdue
    overdue = [r for r in open_rows if r["status"] != config.WAITING and db.from_iso(r["due_at"]) < now]
    in_time = [r for r in resolved if r["resolved_at"] <= r["due_at"]]
    resolution_hours = [hours_between(r["created_at"], r["resolved_at"]) for r in resolved]
    # first response = the first answer a student received
    response_hours = [hours_between(r["created_at"], r["first_reply_at"]) for r in rows if r["first_reply_at"]]
    rated = [r for r in resolved if r["rating"]]

    # requests per day, in the local time of the computer that runs the site
    daily = {}
    for offset in range(days, -1, -1):
        day = (now - timedelta(days=offset)).astimezone().date().isoformat()
        daily[day] = {"date": day, "created": 0, "resolved": 0}
    for row in rows:
        day = db.from_iso(row["created_at"]).astimezone().date().isoformat()
        if day in daily:
            daily[day]["created"] += 1
        if row["resolved_at"]:
            day = db.from_iso(row["resolved_at"]).astimezone().date().isoformat()
            if day in daily:
                daily[day]["resolved"] += 1

    def per_group(column: str, order: list[str]) -> list[dict]:
        result = []
        for label in order:
            group = [r for r in resolved if r[column] == label]
            result.append({
                "label": label,
                "resolved": len(group),
                "averageHours": average([hours_between(r["created_at"], r["resolved_at"]) for r in group]),
                "withinSla": share(sum(r["resolved_at"] <= r["due_at"] for r in group), len(group)),
                "slaHours": config.SLA_HOURS.get(label),
                "averageRating": average([r["rating"] for r in group if r["rating"]]),
                "ratings": sum(bool(r["rating"]) for r in group),
            })
        return result

    # People: the requests of the period that somebody owns, per person
    people = {row["id"]: row for row in conn.execute("SELECT id, name, department FROM staff")}
    by_staff = []
    for staff_id in {r["assignee_id"] for r in rows if r["assignee_id"] is not None}:
        owned = [r for r in rows if r["assignee_id"] == staff_id]
        done = [r for r in owned if r["status"] == "Resolved" and r["resolved_at"]]
        ratings = [r["rating"] for r in done if r["rating"]]
        by_staff.append({
            "name": people[staff_id]["name"],
            "department": people[staff_id]["department"],       # None for an admin
            "open": len(owned) - len(done),
            "resolved": len(done),
            "averageHours": average([hours_between(r["created_at"], r["resolved_at"]) for r in done]),
            "withinSla": share(sum(r["resolved_at"] <= r["due_at"] for r in done), len(done)),
            "averageRating": average(ratings),
            "ratings": len(ratings),
        })
    by_staff.sort(key=lambda person: (-person["resolved"], person["name"]))

    # FAQ: how often an answer under the request form made a request unnecessary
    faq_filter, faq_params = "", []
    if department:
        owned = routing.categories_of(department) or ["-"]          # "-" matches nothing
        faq_filter, faq_params = f" AND category IN ({', '.join('?' * len(owned))})", owned
    deflected, deflected_demo = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(is_demo), 0) FROM faq_deflections WHERE created_at >= ?" + faq_filter,
        [db.to_iso(since), *faq_params]).fetchone()
    faq_rows = conn.execute(
        "SELECT * FROM faq_articles WHERE published = 1" + faq_filter
        + " ORDER BY helpful_yes DESC, views DESC, id LIMIT 5", faq_params).fetchall()
    faq_published = conn.execute(
        "SELECT COUNT(*) FROM faq_articles WHERE published = 1" + faq_filter, faq_params).fetchone()[0]

    departments = list(config.DEPARTMENTS)
    return {
        "days": days,
        "department": department,
        "generatedAt": db.to_iso(now),
        "totals": {
            "total": len(rows),
            "open": len(open_rows),
            "resolved": len(resolved),
            "overdue": len(overdue),
            "urgentOpen": sum(r["priority"] == "Urgent" for r in open_rows),
            "waitingForReview": sum(bool(r["needs_review"]) for r in open_rows),
            "waitingForStudent": sum(r["status"] == config.WAITING for r in rows),
            "unassignedOpen": sum(r["assignee_id"] is None for r in open_rows),
            "demo": sum(bool(r["is_demo"]) for r in rows),
            "unclear": len(unclear),                                  # not counted anywhere else
            "unclearOpen": sum(r["status"] != "Resolved" for r in unclear),
        },
        "byStatus": counted(rows, "status", config.STATUSES),
        "byCategory": counted(rows, "category", config.CATEGORIES),
        "byPriority": counted(rows, "priority", config.PRIORITIES),
        "byDepartment": counted(rows, "department", departments),
        "byLanguage": [{"label": config.LANGUAGES[code], "count": sum(r["language"] == code for r in rows)}
                       for code in config.LANGUAGES],
        "byWorkflow": [{"label": config.WORKFLOWS[key]["label"], "count": sum(r["workflow"] == key for r in rows)}
                       for key in config.WORKFLOWS if key != "unclear"],     # those are counted in totals
        "daily": list(daily.values()),
        "resolution": {
            "averageHours": average(resolution_hours),
            "medianHours": round(median(resolution_hours), 1) if resolution_hours else None,
            "averageFirstResponseHours": average(response_hours),
            "byPriority": per_group("priority", config.PRIORITIES),
            "byDepartment": per_group("department", departments),
            "byStaff": by_staff,
        },
        "sla": {
            "resolved": len(resolved),
            "withinSla": len(in_time),
            "compliance": share(len(in_time), len(resolved)),
            "overdueOpen": len(overdue),
        },
        "satisfaction": {
            # students rate the answer from 1 to 5 after a request is resolved
            "ratings": len(rated),
            "average": average([r["rating"] for r in rated]),
            "satisfiedShare": share(sum(r["rating"] >= 4 for r in rated), len(rated)),
            "responseRate": share(len(rated), len(resolved)),
            "distribution": [{"label": str(stars), "count": sum(r["rating"] == stars for r in rated)}
                             for stars in (5, 4, 3, 2, 1)],
            "reopened": sum(r["reopened_count"] > 0 for r in rows),
            "reopenedShare": share(sum(r["reopened_count"] > 0 for r in rows), len(rows)),
            # the newest low ratings, so that somebody can follow up
            "lowRatings": [
                {"id": r["id"], "rating": r["rating"], "comment": r["rating_comment"],
                 "department": r["department"], "at": r["rated_at"]}
                for r in sorted((r for r in rated if r["rating"] <= 2),
                                key=lambda r: r["rated_at"], reverse=True)[:5]
            ],
        },
        "faq": {
            "published": faq_published,
            # students who found the answer under the request form and did not send a request
            "solvedWithoutRequest": deflected,
            "demoSolved": deflected_demo,       # made up by scripts/seed_demo.py
            "shareOfAllQuestions": share(deflected, deflected + len(rows)),
            "top": [{"question": r["question"], "language": config.LANGUAGES.get(r["language"], r["language"]),
                     "category": r["category"], "views": r["views"], "isDemo": bool(r["is_demo"]),
                     "helped": r["helpful_yes"], "didNotHelp": r["helpful_no"]} for r in faq_rows],
        },
        "ai": {
            # routed by the model without a person or the LLM
            "autoRoutedShare": share(sum(not r["ai_needs_review"] for r in rows), len(rows)),
            "manualReviewShare": share(sum(bool(r["ai_needs_review"]) for r in rows), len(rows)),
            "llmShare": share(sum(r["ai_source"] == "llm" for r in rows), len(rows)),
            "averageConfidence": round(sum(r["ai_confidence"] for r in rows) / len(rows), 3) if rows else None,
            # resolved requests show whether staff had to correct the AI
            "checkedRequests": len(resolved),
            "categoryKept": share(sum(r["ai_category"] == r["category"] for r in resolved), len(resolved)),
            "priorityKept": share(sum(r["ai_priority"] == r["priority"] for r in resolved), len(resolved)),
            "categoryKeptAutoRouted": share(
                sum(r["ai_category"] == r["category"] for r in resolved if not r["ai_needs_review"]),
                sum(not r["ai_needs_review"] for r in resolved)),
        },
    }
