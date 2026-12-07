"""Workflow automation: which process a request follows and when it is due."""

import sqlite3
from datetime import date, datetime, time, timedelta, timezone

from app import config


def choose_workflow(priority: str, needs_review: bool, unclear: bool = False) -> str:
    """Pick the workflow from the triage result.

    unclear           - the description does not look like real words: the student explains first
    urgent_escalation - urgent requests: shortest deadline, admin is notified at once
    manual_review     - the model is not confident: a person checks the category first
    standard          - everything else goes straight to the responsible department
    """
    if unclear:
        return "unclear"
    if priority == "Urgent":
        return "urgent_escalation"
    if needs_review:
        return "manual_review"
    return "standard"


# ------------------------------------------------------------------ working time
# The deadline clock runs only in working time: config.WORK_HOURS (9:00-18:00) of the working
# days (config.WORKING_DAYS without config.HOLIDAYS), by the university's clock. At night and on
# a day off it stops, so a request sent at 01:00 starts to count at 9:00.

def local_zone() -> timezone:
    return timezone(timedelta(hours=config.UTC_OFFSET_HOURS))


def is_working_day(day: date) -> bool:
    return day.weekday() in config.WORKING_DAYS and day not in config.HOLIDAYS


def working_window(day: date) -> tuple[datetime, datetime] | None:
    """The working hours of a day by the university's clock, or None on a day off."""
    if not is_working_day(day):
        return None
    midnight = datetime.combine(day, time(0), local_zone())
    return (midnight + timedelta(hours=config.WORK_HOURS[0]), midnight + timedelta(hours=config.WORK_HOURS[1]))


def add_working_time(start: datetime, seconds: float) -> datetime:
    """The moment when `seconds` of working time have passed after `start`.

    Friday 17:00 + 2 working hours = Monday 10:00: the evening, Saturday and Sunday are
    skipped. A time that runs out exactly at the end of a working day ends at 18:00.
    """
    left = timedelta(seconds=seconds)
    if not config.WORKING_DAYS:          # no working day at all would never end: count every moment
        return start + left
    cursor = start.astimezone(local_zone())
    day = cursor.date()
    while True:
        window = working_window(day)
        if window:
            begin, end = max(window[0], cursor), window[1]
            if begin < end:
                if begin + left <= end:
                    return (begin + left).astimezone(timezone.utc)
                left -= end - begin
        day += timedelta(days=1)


def working_seconds_between(start: datetime, end: datetime) -> int:
    """How many seconds between two moments fall in working time (0 if end is earlier).

    Used for the time the clock was stopped: a question asked on Friday at 12:00 and
    answered on Monday at 12:00 stopped 9 working hours (Friday 12-18, Monday 9-12), not 72.
    """
    if not config.WORKING_DAYS:
        return max(0, int((end - start).total_seconds()))
    total = timedelta()
    start, end = start.astimezone(local_zone()), end.astimezone(local_zone())
    day = start.date()
    while day <= end.date():
        window = working_window(day)
        if window:
            piece = min(window[1], end) - max(window[0], start)
            if piece > timedelta():
                total += piece
        day += timedelta(days=1)
    return int(total.total_seconds())


def due_at(created: datetime, priority: str, paused_seconds: int = 0) -> datetime:
    """Response deadline (SLA): the working hours of the priority plus the working time the
    clock was stopped (waiting for the student, resolved), counted in working time only."""
    return add_working_time(created, config.SLA_HOURS[priority] * 3600 + paused_seconds)


def local_text(iso: str) -> str:
    """A stored UTC time as the university reads it, for emails: 09.11.2026 18:00 (UTC+5)."""
    moment = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    minutes = round(config.UTC_OFFSET_HOURS * 60)
    hours, rest = divmod(abs(minutes), 60)
    zone = f"UTC{'+' if minutes >= 0 else '-'}{hours}" + (f":{rest:02d}" if rest else "")
    return f"{moment.astimezone(local_zone()):%d.%m.%Y %H:%M} ({zone})"


def find_overdue(conn: sqlite3.Connection, now_iso: str) -> list[sqlite3.Row]:
    """Open requests whose deadline has passed and that were not escalated yet.

    Requests that wait for the student's answer are skipped: their clock is stopped.
    """
    return conn.execute(
        """SELECT * FROM requests
           WHERE status NOT IN ('Resolved', ?) AND escalated_at IS NULL AND due_at < ?
           ORDER BY due_at""",
        (config.WAITING, now_iso)).fetchall()
