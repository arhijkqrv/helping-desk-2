"""Deadlines count working time only (task 3.6 of the first audit, task 8 of the second): the
clock runs in the working hours (9:00-18:00) of Monday to Friday, so a deadline never runs out
at night, on a Saturday or a Sunday. An urgent request has 4 working hours, a high one one
working day, a medium one three, a low one five."""

from contextlib import closing
from datetime import date, datetime, timedelta, timezone

import pytest

from app import config, db, services, workflow

KAZAKHSTAN = timezone(timedelta(hours=5))
MONDAY_TO_FRIDAY = {0, 1, 2, 3, 4}
PORTAL = "I can't log in to the student portal, the password reset link does not work"
HOUR = 3600


@pytest.fixture()
def office_hours(monkeypatch):
    """The real week of a university: Monday to Friday, 9:00-18:00, UTC+5 (conftest counts
    every hour of every day, so the other tests keep simple sums of hours)."""
    monkeypatch.setattr(config, "WORKING_DAYS", MONDAY_TO_FRIDAY)
    monkeypatch.setattr(config, "HOLIDAYS", set())
    monkeypatch.setattr(config, "UTC_OFFSET_HOURS", 5.0)
    monkeypatch.setattr(config, "WORK_HOURS", (9.0, 18.0))
    monkeypatch.setattr(config, "WORKDAY_HOURS", 9.0)
    monkeypatch.setattr(config, "SLA_HOURS", config.sla_hours(9.0))


def local(day: int, hour: int, minute: int = 0) -> datetime:
    """A moment of November 2026 by the clock in Kazakhstan. 6 November 2026 is a Friday."""
    return datetime(2026, 11, day, hour, minute, tzinfo=KAZAKHSTAN)


def test_the_time_to_answer_is_four_hours_or_whole_working_days():
    assert config.sla_hours(9.0) == {"Urgent": 4, "High": 9, "Medium": 27, "Low": 45}
    assert config.sla_hours(8.5) == {"Urgent": 4, "High": 8.5, "Medium": 25.5, "Low": 42.5}
    assert config.sla_hours(24.0) == {"Urgent": 4, "High": 24, "Medium": 72, "Low": 120}


def test_a_working_day_given_on_friday_afternoon_ends_on_monday_afternoon(office_hours):
    assert workflow.add_working_time(local(6, 17), 9 * HOUR) == local(9, 17)
    assert workflow.add_working_time(local(6, 17), 2 * HOUR) == local(9, 10)      # the evening is skipped
    assert workflow.add_working_time(local(6, 10), 4 * HOUR) == local(6, 14)      # fits into Friday
    assert workflow.add_working_time(local(6, 9), 9 * HOUR) == local(6, 18)       # a whole day ends at 18:00


def test_a_request_sent_at_night_starts_to_count_at_nine(office_hours):
    """Second audit, N4: a request of Tuesday 01:08 was due at 01:08 on Wednesday."""
    assert workflow.due_at(local(17, 1, 8), "High") == local(17, 18)
    assert workflow.due_at(local(17, 1, 8), "Urgent") == local(17, 13)
    assert workflow.due_at(local(17, 17, 30), "Urgent") == local(18, 12, 30)      # 30 minutes today, 3.5 tomorrow


def test_a_request_sent_on_saturday_is_counted_from_monday(office_hours):
    assert workflow.due_at(local(7, 10), "Urgent") == local(9, 13)
    assert workflow.due_at(local(8, 23), "High") == local(9, 18)
    assert workflow.due_at(local(7, 10), "Low") == local(13, 18)                  # five working days: Friday evening


def test_a_holiday_is_skipped_like_a_weekend(office_hours, monkeypatch):
    monkeypatch.setattr(config, "HOLIDAYS", {date(2026, 11, 9)})                  # Monday off
    assert workflow.add_working_time(local(6, 17), 9 * HOUR) == local(10, 17)


def test_the_deadline_never_runs_out_at_night_or_on_a_day_off(office_hours):
    start = local(2, 0, 30)                                                       # Monday 00:30
    for hours in range(7 * 24):                                                   # a request every hour of a week
        created = start + timedelta(hours=hours)
        for priority in config.PRIORITIES:
            due = workflow.due_at(created, priority).astimezone(KAZAKHSTAN)
            assert due.weekday() in MONDAY_TO_FRIDAY, (created, priority, due)
            assert local(2, 9).time() < due.time() <= local(2, 18).time(), (created, priority, due)
            assert due - created >= timedelta(hours=config.SLA_HOURS[priority])   # never shorter


def test_every_hour_counts_without_working_hours(monkeypatch):
    monkeypatch.setattr(config, "WORKING_DAYS", set(range(7)))
    monkeypatch.setattr(config, "HOLIDAYS", set())
    monkeypatch.setattr(config, "WORK_HOURS", (0.0, 24.0))
    assert workflow.add_working_time(local(6, 18), 24 * HOUR) == local(7, 18)


def test_waiting_time_is_counted_in_working_time_only(office_hours):
    assert workflow.working_seconds_between(local(6, 12), local(9, 12)) == 9 * HOUR    # Fri 12-18, Mon 9-12
    assert workflow.working_seconds_between(local(7, 9), local(8, 20)) == 0            # all on the weekend
    assert workflow.working_seconds_between(local(10, 20), local(11, 8)) == 0          # all at night
    assert workflow.working_seconds_between(local(9, 12), local(6, 12)) == 0           # end before start


def test_a_question_over_the_weekend_does_not_eat_the_deadline(client, office_hours):
    created = local(6, 10)                                                        # Friday 10:00
    with closing(db.connect()) as conn:
        row = services.create_request(conn, "Aida Test", "aida@university.edu", PORTAL,
                                      now=created, consent=True)
        row, _ = services.update_request(conn, row, "IT", priority="High", now=created)
        assert db.from_iso(row["due_at"]) == local(9, 10)                        # Monday 10:00: 8 hours on Friday, 1 on Monday
        row, _ = services.staff_reply(conn, row, "IT", "What is your login?", then="wait",
                                      now=local(6, 12))                           # 2 of the 9 hours used
        row, _ = services.student_reply(conn, row, "It is aida.t", now=local(9, 12))
    assert row["paused_seconds"] == 9 * HOUR                                      # Friday 12-18 and Monday 9-12
    assert db.from_iso(row["due_at"]) == local(10, 10)                           # Tuesday 10:00: the 7 hours left
    assert not services.is_overdue(row, local(10, 9, 59))


def test_emails_show_the_deadline_by_the_university_clock(office_hours, monkeypatch):
    assert workflow.local_text("2026-11-09T13:00:00Z") == "09.11.2026 18:00 (UTC+5)"
    monkeypatch.setattr(config, "UTC_OFFSET_HOURS", 5.5)
    assert workflow.local_text("2026-11-09T13:00:00Z") == "09.11.2026 18:30 (UTC+5:30)"


def test_days_and_hours_are_read_from_the_env_file(monkeypatch):
    monkeypatch.setenv("WORKING_DAYS", "Mon, tue,wed,thu,fri,Saturday")
    assert config.env_days("WORKING_DAYS", ["mon"]) == {0, 1, 2, 3, 4, 5}
    monkeypatch.setenv("WORKING_DAYS", "every day")                               # nothing known: the default
    assert config.env_days("WORKING_DAYS", ["mon", "tue"]) == {0, 1}
    monkeypatch.setenv("HOLIDAYS", "2026-12-16, 16.12.2026,2027-01-01")           # the middle one is skipped
    assert config.env_dates("HOLIDAYS") == {date(2026, 12, 16), date(2027, 1, 1)}
    for value, hours in (("09:00-18:00", (9.0, 18.0)), ("8:30 - 17:30", (8.5, 17.5)), ("9-18", (9.0, 18.0)),
                         ("18:00-09:00", (9.0, 18.0)), ("from nine", (9.0, 18.0)), ("00:00-24:00", (0.0, 24.0))):
        monkeypatch.setenv("WORK_HOURS", value)
        assert config.env_work_hours("WORK_HOURS", (9.0, 18.0)) == hours, value


def test_the_home_page_learns_the_working_time(client, office_hours, monkeypatch):
    body = client.get("/api/config").json()
    assert body["daysOff"] == [5, 6] and body["holidays"] is False and body["workHours"] == [9, 18]
    assert body["slaHours"] == {"Urgent": 4, "High": 9, "Medium": 27, "Low": 45}
    monkeypatch.setattr(config, "HOLIDAYS", {date(2026, 12, 16)})
    assert client.get("/api/config").json()["holidays"] is True


def test_the_request_page_learns_the_working_time_too(client, submit, office_hours):
    """Next to the deadline of a request the page says "Only working time counts: 9:00–18:00.
    Not counted: Saturday and Sunday." (deadlineNote in public/common.js)."""
    sent = submit(PORTAL)
    assert sent["daysOff"] == [5, 6] and sent["holidays"] is False and sent["workHours"] == [9, 18]
