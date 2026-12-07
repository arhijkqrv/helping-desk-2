"""Fill the database with demo requests so the dashboard and analytics have data.

    python -m scripts.seed_demo            add demo requests spread over the last 30 days
    python -m scripts.seed_demo --reset    remove earlier demo requests first, then add;
                                           the demo people get their demo passwords back
    python -m scripts.seed_demo --clear    only remove demo requests

Demo requests are marked (is_demo = 1): they never send email and are never
exported as training feedback.

Every text goes through the real AI triage. The texts have a known correct
answer (they come from the DEV half of the gold set and from the training
set), so where the AI is wrong the script plays the role of staff and corrects
it. The analytics page therefore shows honest agreement numbers for this data.

The script also plays out conversations (answers from the ready templates,
questions to the student, ratings, a few reopened requests), so the dashboard,
the tracking page and the satisfaction numbers have something to show.
The work is done by the demo people of app/config.py: whoever answers a request
becomes its owner, exactly as on the real site. The three demo students own a few
requests each, so "My requests" has something to show; the other requests come
from made-up students.

Besides hand-written requests the texts include real questions of students from the
survey (ml/data/survey_questions.csv, only the parts that are not used for training).

It also adds example FAQ answers (scripts/demo_faq.py) with made-up view and
"this helped" counters. --clear removes them together with the demo requests.
"""

import argparse
import random
import re
from collections import Counter
from contextlib import closing
from datetime import timedelta

from app import accounts, config, db, faq, routing, services, students
from app.ai import classifier
from ml import train
from scripts.demo_faq import DEMO_FAQ

SEED = 7
DAYS = 30
# The demo students of app/config.py write in their own language: Kazakh, Russian, English.
STUDENT_LANGUAGES = ("kk", "ru", "en")
OWNED_PER_STUDENT = 3          # simulated requests of every demo student, besides a fresh one
EXTRA_SYNTHETIC = 30
SURVEY_QUESTIONS = 100        # real questions of students (ml/data/survey_questions.csv), never used for training
# Open requests nobody finished: the queue shows a few overdue ones (the "Overdue" counter and the
# escalation to the admin), not a desk that ignores its students. They were sent at least
# FORGOTTEN_AFTER_DAYS ago, so they are past even five working days. Every other open request is
# still within its deadline on the day the script runs: run it again the day before a defense.
FORGOTTEN = 4
FORGOTTEN_AFTER_DAYS = 8

# Fresh requests with unusual wording: the model is not confident about them, so
# they wait in the Student Support queue and show the "manual review" workflow.
UNCLEAR_REQUESTS = [
    "Someone took my backpack from the reading hall while I was away for five minutes",
    "Можно ли получить справку для посольства на английском языке?",
    "Подскажите, где можно пройти флюорографию для допуска к занятиям?",
]

# Requests that show the conversation features: (text, what happened so far)
#   "waiting" = the desk asked a question and waits for the student
#   "replied" = the student has just answered and waits for the desk
SHOWCASE_REQUESTS = [
    ("Moodle shows an error when I try to upload my assignment", "waiting"),
    ("Оплатила обучение, но в системе всё ещё висит долг", "waiting"),
    ("Жатақханадағы бөлмемізде жарық сөніп қалды", "replied"),
]

STUDENT_ANSWERS = {
    "en": "Thank you. It started two days ago. I tried again this morning and it is still the same.",
    "ru": "Спасибо. Началось два дня назад. Сегодня утром попробовал ещё раз — то же самое.",
    "kk": "Рақмет. Екі күн бұрын басталды. Бүгін таңертең қайта тексердім — бәрібір солай.",
}
RATING_COMMENTS = {
    "good": {"en": "Fast and clear, thank you!", "ru": "Быстро помогли, спасибо!",
             "kk": "Тез көмектестіңіздер, рақмет!"},
    "bad": {"en": "It took too long to get an answer.", "ru": "Слишком долго ждал ответа.",
            "kk": "Жауапты тым ұзақ күттім."},
}
REOPEN_TEXT = {
    "en": "The problem came back, it is not solved.",
    "ru": "Проблема вернулась, она не решена.",
    "kk": "Мәселе қайта шықты, шешілген жоқ.",
}

FIRST_NAMES = ["Aigerim", "Dias", "Madina", "Nurlan", "Aruzhan", "Timur", "Dana", "Yerlan", "Kamila",
               "Alikhan", "Saule", "Arman", "Zarina", "Daniyar", "Anna", "Ivan", "Maria", "Sergey",
               "Emily", "James", "Aisha", "Bekzat", "Tomiris", "Ruslan"]
LAST_NAMES = ["Akhmetov", "Nurgaliyeva", "Kim", "Ivanov", "Suleimenova", "Zhumabayev", "Petrova",
              "Omarov", "Smith", "Kassymova", "Tulegenov", "Lee", "Abenova", "Sadykov"]


def clear_demo(conn) -> int:
    """The demo requests with their files (also the examples of the System check page) and the
    example FAQ answers."""
    rows = conn.execute("SELECT id FROM requests WHERE is_demo = 1").fetchall()
    for row in rows:
        services.delete_request(conn, row["id"])
    conn.execute("DELETE FROM faq_deflections WHERE is_demo = 1")
    conn.execute("DELETE FROM faq_articles WHERE is_demo = 1")
    conn.commit()
    faq.invalidate()
    return len(rows)


def add_demo_faq(conn, rng: random.Random, now) -> int:
    """Example FAQ answers with made-up counters, so the FAQ page and its numbers are not empty."""
    count = 0
    for category, versions in DEMO_FAQ:
        for language, (question, answer) in versions.items():
            row = faq.create(conn, config.ADMIN_NAME, category=category, language=language,
                             question=question, answer=answer, is_demo=True)
            views = rng.randint(8, 90)
            helped = rng.randint(views // 4, views // 2)
            conn.execute("UPDATE faq_articles SET views = ?, helpful_yes = ?, helpful_no = ? WHERE id = ?",
                         (views, helped, rng.randint(0, max(1, views // 12)), row["id"]))
            # some of the "this helped" clicks were made under the request form
            for _ in range(rng.randint(0, max(1, helped // 6))):
                conn.execute(
                    "INSERT INTO faq_deflections (article_id, category, language, is_demo, created_at) "
                    "VALUES (?, ?, ?, 1, ?)",
                    (row["id"], category, language, db.to_iso(random_created(rng, now))))
            count += 1
    conn.commit()
    return count


def random_created(rng: random.Random, now, newest_days: float = 0):
    """A moment in the last DAYS days (not newer than newest_days): fewer requests at night and
    at weekends."""
    while True:
        moment = now - timedelta(days=rng.uniform(newest_days, DAYS))
        local = moment.astimezone()
        if local.weekday() >= 5 and rng.random() < 0.6:
            continue
        if not 8 <= local.hour < 22 and rng.random() < 0.85:
            continue
        return moment.replace(microsecond=0)


def mark_escalated(conn, row, until) -> None:
    """The deadline passed while the request was still open -> it was escalated."""
    due = db.from_iso(row["due_at"])
    if until > due:
        conn.execute("UPDATE requests SET escalated_at = ? WHERE id = ?", (db.to_iso(due), row["id"]))
        services.add_event(conn, row["id"], "escalated", "System",
                           "Response deadline passed - escalated to the help desk admin",
                           public=False, at=due)
        conn.commit()


def somebody_from(conn, rng: random.Random, department: str) -> dict:
    """A person of the department who does the work in the demo, as {"name", "id"}.
    Without accounts in the department its name is used, and nobody owns the request."""
    team = accounts.team(conn, department)
    if not team:
        return {"name": routing.label(department), "id": None}
    person = rng.choice(team)
    return {"name": person["name"], "id": person["id"]}


def ready_answer(row, index: int) -> str:
    """One of the seeded reply templates in the language of the request.
    index: 0 = working on it, 1 = need more details, 2 = solved."""
    bodies = [body for language, _, body in config.TEMPLATE_SEED if language == row["language"]]
    return bodies[index].format(name=row["name"].split()[0], code=row["tracking_code"],
                                department=routing.label(row["department"]))


GREETING = re.compile(r"^(hello|hi|hey|good (morning|afternoon|evening)|dear [\w ]+|здравствуйте|привет|"
                      r"добрый (день|вечер)|сәлеметсіз бе|сәлем|қайырлы (күн|кеш))[\s,.!]*", re.IGNORECASE)


def subject_from(text: str) -> str:
    """A subject the way students write one: the first words of the request, without the greeting."""
    sentences = [GREETING.sub("", part).strip() for part in re.split(r"(?<=[.!?])\s+", text.strip())]
    sentence = next((part for part in sentences if len(part.split()) >= 3), text.strip())
    words = sentence.split()
    subject = " ".join(words[:6]).rstrip(",:;")
    return subject + "…" if len(words) > 6 else subject


def demo_students(conn, now) -> dict:
    """language -> the demo student who writes in it; empty when DEMO_MODE is off.
    Their accounts are dated before the demo period, as if they had been there all along."""
    found = {}
    for language, (_, email, _) in zip(STUDENT_LANGUAGES, config.DEMO_STUDENTS):
        row = students.find_by_email(conn, email)
        if row is not None and row["is_demo"]:
            since = db.to_iso(now - timedelta(days=DAYS + 5))
            conn.execute("UPDATE students SET created_at = ?, consent_at = ? WHERE id = ?", (since, since, row["id"]))
            found[language] = students.get(conn, row["id"])
    conn.commit()
    return found


def new_demo_request(conn, rng: random.Random, text: str, created, owner=None):
    """A request of a demo student (owner) or of a made-up student without an account."""
    if owner is None:
        first, last = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
        name, email, student_id, consent_at = f"{first} {last}", f"{first}.{last}@student.example.edu".lower(), None, None
    else:
        name, email, student_id, consent_at = owner["name"], owner["email"], owner["id"], owner["consent_at"]
    return services.create_request(conn, name, email, text, subject=subject_from(text),
                                   student_id=student_id, consent_at=consent_at,
                                   now=created, is_demo=True, consent=True)


def owner_for(rng: random.Random, text: str, owners: dict, owned: Counter):
    """Now and then a simulated request belongs to the demo student of its language."""
    language = classifier.detect_language(text)
    if language in owners and owned[language] < OWNED_PER_STUDENT and rng.random() < 0.15:
        owned[language] += 1
        return owners[language]
    return None


def simulate(conn, rng: random.Random, example: dict, now, owners: dict, owned: Counter,
             forgotten: bool = False) -> None:
    owner = owner_for(rng, example["text"], owners, owned)
    created = random_created(rng, now, FORGOTTEN_AFTER_DAYS if forgotten else 0)
    row = new_demo_request(conn, rng, example["text"], created, owner)
    created = db.from_iso(row["created_at"])

    # A forgotten request: the dashboard also has overdue ones to show.
    if forgotten and rng.random() < 0.5:
        mark_escalated(conn, row, now)
        return   # nobody opened it: still "New"

    # somebody looks at the request after a while
    started = created + timedelta(hours=config.SLA_HOURS[row["priority"]] * rng.uniform(0.03, 0.5))
    if started > now:
        return   # still "New"

    # staff corrects the AI where it was wrong (the true answer is known for demo texts)
    true_department = routing.route(example["category"], False)
    true_priority = example.get("priority")          # the survey questions have no priority label
    new_priority = true_priority if true_priority and row["priority"] != true_priority and rng.random() < 0.7 else None
    row, _ = services.update_request(conn, row, somebody_from(conn, rng, row["department"])["name"],
                                     department=true_department, priority=new_priority, now=started)

    # the first answer: "we are working on it". It moves the request to "In Progress"
    # and makes the person who answers its owner.
    agent = somebody_from(conn, rng, row["department"])
    last_step = started + timedelta(minutes=rng.randint(1, 20))
    row, _ = services.staff_reply(conn, row, agent["name"], ready_answer(row, 0), now=last_step,
                                  staff_id=agent["id"])
    if forgotten:
        mark_escalated(conn, row, now)
        return   # started but never finished

    # sometimes the desk needs more details and waits for the student
    if rng.random() < 0.12:
        last_step += timedelta(minutes=rng.randint(10, 120))
        if last_step > now:
            return
        row, _ = services.staff_reply(conn, row, agent["name"], ready_answer(row, 1),
                                      then="wait", now=last_step, staff_id=agent["id"])
        last_step += timedelta(hours=rng.uniform(1, 30))
        if last_step > now:
            return   # still waiting for the student
        row, _ = services.student_reply(conn, row, STUDENT_ANSWERS[row["language"]], now=last_step)

    # most requests are closed within the deadline, some are late
    hours = config.SLA_HOURS[row["priority"]] * rng.betavariate(2, 4) * 1.9
    resolved = max(created + timedelta(hours=hours), last_step + timedelta(minutes=30))
    due = db.from_iso(row["due_at"])
    if resolved > now and due > now:
        return   # still in progress, within its deadline
    if resolved > now:
        # the deadline passed while the desk worked on it: it was answered late, before now
        resolved = min(now, max(last_step + timedelta(minutes=30), due + timedelta(hours=rng.uniform(1, 12))))
    on_time = resolved <= due
    row, _ = services.staff_reply(conn, row, agent["name"], ready_answer(row, 2),
                                  then="resolve", now=resolved, staff_id=agent["id"])
    mark_escalated(conn, row, resolved)

    # about 60% of students rate the answer; late answers get lower marks
    rated_at = resolved + timedelta(hours=rng.uniform(0.2, 20))
    rating = None
    if rng.random() < 0.6 and rated_at <= now:
        rating = rng.choices([5, 4, 3, 2, 1], weights=[55, 30, 9, 4, 2] if on_time else [10, 25, 30, 20, 15])[0]
        comment = None
        if rng.random() < 0.35:
            comment = RATING_COMMENTS["good" if rating >= 4 else "bad"][row["language"]]
        row = services.rate_request(conn, row, rating, comment, now=rated_at)

    # a few students come back: the problem is not solved. The desk solves it again a few hours
    # later; one reopened today may still be open (its deadline goes on where it stopped).
    reopened_at = resolved + timedelta(hours=rng.uniform(2, 40))
    if rng.random() < 0.04 and (rating is None or rating <= 3) and reopened_at <= now:
        reopened_at = max(reopened_at, rated_at) + timedelta(minutes=5)
        row, _ = services.reopen_request(conn, row, REOPEN_TEXT[row["language"]], now=reopened_at)
        solved_again = reopened_at + timedelta(hours=rng.uniform(2, 20))
        if solved_again <= now:
            services.staff_reply(conn, row, agent["name"], ready_answer(row, 2),
                                 then="resolve", now=solved_again, staff_id=agent["id"])


def add_showcase(conn, rng: random.Random, now, owners: dict) -> int:
    """Fresh requests that always show manual review, waiting and a new answer from a student.
    The waiting ones belong to the demo students, so each of them has a question to answer."""
    for index, text in enumerate(UNCLEAR_REQUESTS):
        new_demo_request(conn, rng, text, now - timedelta(minutes=25 * (index + 1)))
    for index, (text, state) in enumerate(SHOWCASE_REQUESTS):
        created = now - timedelta(hours=7 + index)
        row = new_demo_request(conn, rng, text, created, owners.get(classifier.detect_language(text)))
        agent = somebody_from(conn, rng, row["department"])
        row, _ = services.staff_reply(conn, row, agent["name"], ready_answer(row, 1),
                                      then="wait", now=created + timedelta(minutes=40), staff_id=agent["id"])
        if state == "replied":
            services.student_reply(conn, row, STUDENT_ANSWERS[row["language"]],
                                   now=now - timedelta(minutes=35))
    return len(UNCLEAR_REQUESTS) + len(SHOWCASE_REQUESTS)


def seed_if_empty() -> bool:
    """Add the demo data to a database that has no requests at all, that is a new one.
    The site calls it on its first request when SEED_DEMO_DATA is on (on Vercel a database in a
    file is new after every restart, defect D-16; Turso gets the data once). True when the data
    was added."""
    db.init_db()
    if has_requests():
        return False
    # With Turso the work is done in a working copy (seed below), and the check is made again
    # in it: when another copy of the server added the data in the meantime, the rows of this
    # copy collide with them and are not sent.
    with db.working_copy():
        if has_requests():
            return False
        seed()
    return True


def has_requests() -> bool:
    with closing(db.connect()) as conn:
        return conn.execute("SELECT 1 FROM requests LIMIT 1").fetchone() is not None


def main() -> None:
    parser = argparse.ArgumentParser(description="Add or remove demo requests.")
    parser.add_argument("--reset", action="store_true", help="remove earlier demo requests first")
    parser.add_argument("--clear", action="store_true", help="only remove demo requests")
    args = parser.parse_args()
    seed(reset=args.reset, clear=args.clear)


def seed(reset: bool = False, clear: bool = False) -> None:
    """What the command does: add the demo data; --reset removes the earlier demo data first,
    --clear only removes it. With Turso the work is done in a local copy of the database, which
    then goes to Turso in one transaction (app/db.py, working_copy)."""
    if db.on_turso():
        db.init_db()
        with db.working_copy():
            seed(reset=reset, clear=clear)
        return
    db.init_db()
    classifier.load()
    with closing(db.connect()) as conn:
        routing.load(conn)
        if reset or clear:
            print(f"Removed {clear_demo(conn)} demo requests")
        if clear:
            return
        if reset:
            db.seed_staff(conn, restore=True)      # demo people as they were: passwords, departments
            db.seed_students(conn, restore=True)   # demo students as well
            conn.execute("DELETE FROM password_resets")   # links for a forgotten password from the rehearsal
            conn.commit()

        rng = random.Random(SEED)
        examples = [row for row in train.read_csv(train.GOLD_PATH) if row["split"] == "dev"]
        examples += rng.sample(train.read_csv(train.TRAIN_PATH), EXTRA_SYNTHETIC)
        survey = train.read_survey()
        real = survey["dev"] + survey["test"]
        examples += rng.sample(real, min(SURVEY_QUESTIONS, len(real)))
        rng.shuffle(examples)
        now = db.utcnow()
        owners, owned = demo_students(conn, now), Counter()
        forgotten = set(rng.sample(range(len(examples)), FORGOTTEN))
        for index, example in enumerate(examples):
            simulate(conn, rng, example, now, owners, owned, forgotten=index in forgotten)
        total = len(examples) + add_showcase(conn, rng, now, owners)
        print(f"Added {total} demo requests over the last {DAYS} days")
        print(f"Added {add_demo_faq(conn, rng, now)} example FAQ answers")


if __name__ == "__main__":
    main()
