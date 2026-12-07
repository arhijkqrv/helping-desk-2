"""Central settings.

Everything a team may want to change lives here or in the .env file:
departments, priority levels, response deadlines (SLA), workflows, limits.
"""

import os
import secrets
import tempfile
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]      # date.weekday(): 0 = Monday


def env_days(name: str, default: list[str]) -> set[int]:
    """Days of the week from a line such as "mon,tue,wed,thu,fri" (0 = Monday ... 6 = Sunday).
    Unknown words are skipped; a line without one known day gives the default."""
    words = [part.strip().lower()[:3] for part in (os.getenv(name) or "").split(",")]
    days = {WEEKDAYS.index(word) for word in words if word in WEEKDAYS}
    return days or {WEEKDAYS.index(word) for word in default}


def env_work_hours(name: str, default: tuple[float, float]) -> tuple[float, float]:
    """Working hours from a line such as "09:00-18:00" as (9.0, 18.0). A line that can not be
    read is reported in the console and the default is used, so a typo does not stop the site."""
    value = (os.getenv(name) or "").strip()
    if not value:
        return default
    try:
        start, end = (part.strip() for part in value.split("-"))
        hours = tuple(int(text.split(":")[0]) + (int(text.split(":")[1]) / 60 if ":" in text else 0)
                      for text in (start, end))
    except ValueError:
        hours = ()
    if len(hours) != 2 or not 0 <= hours[0] < hours[1] <= 24:
        print(f"{name}: '{value}' is not like 09:00-18:00, the default is used")
        return default
    return hours


def whole(hours: float) -> float | int:
    """9.0 -> 9, so that the pages show "9", not "9.0"."""
    return int(hours) if float(hours).is_integer() else hours


def env_dates(name: str) -> set[date]:
    """Dates from a line such as "2026-12-16,2027-01-01". A date that can not be read is
    reported in the console and skipped, so a typo does not stop the site."""
    dates = set()
    for part in (os.getenv(name) or "").split(","):
        if part.strip():
            try:
                dates.add(date.fromisoformat(part.strip()))
            except ValueError:
                print(f"{name}: '{part.strip()}' is not a date like 2026-12-16, skipped")
    return dates


# ----------------------------------------------------------------------- paths
# On Vercel (vercel.com) the project folder is read-only: only the temporary folder can be
# written, and Vercel empties it whenever it starts a new copy of the server. So a database in
# a file lives there only until the next restart (defect D-16); with Turso (below) it lasts.
# Vercel sets VERCEL=1 by itself; any other host where the project can not be written counts too.
ON_VERCEL = bool(os.getenv("VERCEL"))
_PROJECT_DATA = BASE_DIR / "data"
READ_ONLY_HOST = ON_VERCEL or not os.access(_PROJECT_DATA if _PROJECT_DATA.exists() else BASE_DIR, os.W_OK)
DATA_DIR = Path(os.getenv("DATA_DIR")
                or (Path(tempfile.gettempdir()) / "helping-desk" if READ_ONLY_HOST else _PROJECT_DATA))
DB_PATH = DATA_DIR / "helpdesk.sqlite3"
# Turso (turso.tech): a database in the cloud, free for a site of this size (app/turso.py).
# With these two settings the data, the files of conversations and the sign-in key are kept there,
# so on Vercel nothing is lost on a restart. Without them the database is the file above.
TURSO_DATABASE_URL = (os.getenv("TURSO_DATABASE_URL") or "").strip()
TURSO_AUTH_TOKEN = (os.getenv("TURSO_AUTH_TOKEN") or "").strip()
PUBLIC_DIR = BASE_DIR / "public"
MODEL_DIR = BASE_DIR / "ml" / "model"
MODEL_PATH = MODEL_DIR / "model.joblib"
METRICS_PATH = MODEL_DIR / "metrics.json"
LETTER_PAIRS_PATH = MODEL_DIR / "letter_pairs.json"     # the "real words?" check (app/ai/quality.py)

# ---------------------------------------------------------------------- server
PORT = int(os.getenv("PORT") or 3000)


def default_base_url() -> str:
    """This computer; on Vercel the address of the project, which Vercel gives without https://."""
    vercel_address = (os.getenv("VERCEL_PROJECT_PRODUCTION_URL") or os.getenv("VERCEL_URL") or "").strip()
    if ON_VERCEL and vercel_address:
        return "https://" + vercel_address
    return f"http://localhost:{PORT}"


BASE_URL = (os.getenv("BASE_URL") or default_base_url()).rstrip("/")


def is_this_computer(url: str) -> bool:
    """True for an address that only this computer opens: localhost, 127.0.0.1 or ::1."""
    return urlsplit(url).hostname in {"localhost", "127.0.0.1", "::1"}


# DEMO_MODE=true shows the demo accounts on the login page (handy for a defense).
# Without the line it is on only while BASE_URL is this computer, so a site put online
# with its real BASE_URL never shows demo passwords by mistake (defect D-07). On Vercel it is
# off without the line even if Vercel does not tell the address.
DEMO_MODE = env_bool("DEMO_MODE", is_this_computer(BASE_URL) and not READ_ONLY_HOST)
# A database without any requests gets the demo requests and example FAQ answers by itself on
# the first request (scripts/seed_demo.py), only in demo mode. On by default on Vercel, where the
# database is new after every restart; on this computer python -m scripts.seed_demo does it.
SEED_DEMO_DATA = env_bool("SEED_DEMO_DATA", READ_ONLY_HOST)

# ------------------------------------------------------------ domain vocabulary
CATEGORIES = ["Academic", "Finance", "IT", "Student Affairs", "Accommodation", "Other"]
PRIORITIES = ["Low", "Medium", "High", "Urgent"]  # ordered from least to most urgent
STATUSES = ["New", "In Progress", "Waiting for student", "Resolved"]
WAITING = "Waiting for student"   # the desk asked a question; the deadline clock is stopped
LANGUAGES = {"en": "English", "ru": "Russian", "kk": "Kazakh"}
UNKNOWN_LANGUAGE = "unknown"      # a description that does not look like real words has no language

# What the student sees when the description does not look like real words (app/ai/quality.py).
UNCLEAR_TEXT_ERROR = ("We could not understand the description. Please describe the problem in words: "
                      "what happened, where and since when.")

# The units of the university that answer requests. Their internal names never change;
# the names shown to people can be changed by an admin (Routing page, app/routing.py).
DEPARTMENTS = ["Academic", "Finance", "IT", "Student Affairs", "Accommodation", "Other"]
DEPARTMENT_LABELS = {"Other": "Student Support"}        # default names shown to people
ADMIN_NAME = "Admin"

# Default routing rules; an admin can change them on the Routing page.
# Responsible university unit for every category (one-to-one, as in the first version).
CATEGORY_TO_DEPARTMENT = {category: category for category in CATEGORIES}
# Requests the model is not sure about go to this desk for a human check.
TRIAGE_DEPARTMENT = "Other"
# An admin may move the confidence threshold for the manual check within these limits.
THRESHOLD_RANGE = (0.30, 0.95)
DEPARTMENT_LABEL_MAX = 40


# The deadline clock runs only in working time: WORK_HOURS of the working days, by the
# university's clock (all of Kazakhstan is UTC+5 since March 2024). It stops at night, on
# Saturday, Sunday and the holidays in .env, so a deadline never falls at night (app/workflow.py).
UTC_OFFSET_HOURS = float(os.getenv("UTC_OFFSET_HOURS") or 5)
WORKING_DAYS = env_days("WORKING_DAYS", ["mon", "tue", "wed", "thu", "fri"])
WORK_HOURS = env_work_hours("WORK_HOURS", (9.0, 18.0))          # WORK_HOURS=09:00-18:00 in .env
WORKDAY_HOURS = WORK_HOURS[1] - WORK_HOURS[0]
# Public holidays and moved days off, as dates: HOLIDAYS=2026-12-16,2027-01-01
HOLIDAYS = env_dates("HOLIDAYS")

# Response deadline in working hours for every priority level: 4 working hours for an urgent
# request, one working day for a high one, three for a medium one, five for a low one.
# A request sent on Friday at 17:00 with one working day is due on Monday at 17:00.
def sla_hours(workday: float) -> dict:
    """The working hours to answer for each priority, with a working day of `workday` hours."""
    return {"Urgent": 4, "High": whole(workday), "Medium": whole(3 * workday), "Low": whole(5 * workday)}


SLA_HOURS = sla_hours(WORKDAY_HOURS)

# The workflow is chosen automatically for every request (see app/workflow.py).
WORKFLOWS = {
    "standard": {
        "label": "Standard",
        "description": "Sent straight to the responsible department with the normal deadline.",
        "actions": [
            "Notify the department by email",
            "Send the student a confirmation with a tracking code",
            "Escalate to the admin if the deadline passes",
        ],
    },
    "urgent_escalation": {
        "label": "Urgent escalation",
        "description": "Urgent request: shortest deadline, shown first, admin is notified at once.",
        "actions": [
            "Notify the department by email with an [URGENT] mark",
            "Notify the help desk admin immediately",
            "Send the student a confirmation with a tracking code",
        ],
    },
    "manual_review": {
        "label": "Manual review",
        "description": "The model was not confident, so the support desk checks the category first.",
        "actions": [
            "Send the request to the support desk instead of guessing",
            "Show the model's best guess so a person can confirm or correct it",
            "Save the correction as feedback for the next training run",
        ],
    },
    "unclear": {
        "label": "Unclear text",
        "description": "The description does not look like real words. No department works on it "
                       "until the student explains the problem.",
        "actions": [
            "Ask the student automatically to describe the problem",
            "Keep the request out of the statistics while it is not understood",
            "Route it with the AI as soon as the student explains; close it if nobody answers",
        ],
    },
}

# --------------------------------------------------------- workflow automation
# All times can be changed in .env; the defaults suit a real help desk.
REMIND_STUDENT_AFTER_HOURS = float(os.getenv("REMIND_STUDENT_AFTER_HOURS") or 48)
# The server runs them by itself once a minute (app/main.py). The tests switch this off and
# call services.run_automations themselves, so that it never runs in the middle of a test.
AUTOMATIONS_IN_BACKGROUND = env_bool("AUTOMATIONS_IN_BACKGROUND", True)
AUTO_CLOSE_AFTER_HOURS = float(os.getenv("AUTO_CLOSE_AFTER_HOURS") or 120)
REOPEN_WINDOW_DAYS = float(os.getenv("REOPEN_WINDOW_DAYS") or 7)
# Personal data of resolved requests is removed after this many days (0 = keep forever).
RETENTION_DAYS = float(os.getenv("RETENTION_DAYS") or 365)

# What the system does by itself. Shown on the "AI model" page and in the README.
AUTOMATIONS = [
    {"when": "A student is typing a request",
     "then": "Similar answers from the FAQ are suggested; if one helps, no request is needed."},
    {"when": "A request arrives",
     "then": "AI sets the category, priority, department, workflow and deadline; "
             "the department and the student get an email."},
    {"when": "The priority is Urgent",
     "then": "Shortest deadline, [URGENT] mark, the admin is notified at once."},
    {"when": "The model is not sure about the category",
     "then": "The request goes to Student Support for a manual check instead of a guess."},
    {"when": "The description does not look like real words",
     "then": "Before sending, the student is asked to describe the problem in words; "
             "the text can still be sent as it is."},
    {"when": "Such a text is sent anyway",
     "then": "No department gets it: the student receives an automatic question, the request waits "
             "for the answer and stays out of the statistics."},
    {"when": "The student explains an unclear request",
     "then": "The AI reads the explanation and routes the request like a new one; an explanation that "
             "is not clear either goes to a person of Student Support."},
    {"when": "Somebody starts working on a request that nobody owns",
     "then": "That person becomes the owner of the request; colleagues see who has it."},
    {"when": "Staff answers the student",
     "then": "The student gets the answer by email; the time of the first answer is recorded."},
    {"when": "Staff asks the student a question",
     "then": "Status becomes \"Waiting for student\" and the deadline clock stops."},
    {"when": "The student answers",
     "then": "Status returns to \"In Progress\", the deadline moves by the waiting time, "
             "the department gets an email."},
    {"when": f"The student is silent for {REMIND_STUDENT_AFTER_HOURS:g} hours",
     "then": "A reminder is sent to the student."},
    {"when": f"The student is silent for {AUTO_CLOSE_AFTER_HOURS:g} hours",
     "then": "The request is closed automatically."},
    {"when": "The deadline passes",
     "then": "The request is escalated to the admin."},
    {"when": "A request is moved to another department, or the account of its owner is switched off",
     "then": "The request becomes free again, so that it does not hang on a person who can not answer."},
    {"when": "A request is resolved",
     "then": f"The student is asked to rate the answer and can reopen the request for {REOPEN_WINDOW_DAYS:g} days."},
    {"when": f"{RETENTION_DAYS:g} days after a request is resolved",
     "then": "Name, email and texts are removed; only anonymous statistics stay."},
]

# ------------------------------------------------------------------------- FAQ
# Suggestions under the request form: how long the text must be, how many answers
# to show and how similar an answer must be (0 = nothing in common, 1 = the same text).
FAQ_SUGGEST_MIN_CHARS = 12
FAQ_SUGGEST_LIMIT = 3
# 0.14 was chosen together with the category boost of app/faq.py on 30 test questions and 7
# phrasings of the second audit against the example answers (tests/test_faq.py): 34 of 37 right,
# 30 without the boost. Check it again once the real answers of the university are in.
FAQ_SUGGEST_MIN_SCORE = float(os.getenv("FAQ_SUGGEST_MIN_SCORE") or 0.14)
FAQ_QUESTION_MAX = 200
FAQ_ANSWER_MAX = 4000
# Machine translation of FAQ answers (app/translate.py, optional): the folder made by
# scripts/convert_tilmash.py. Without it the editor simply has no "Translate" button.
TRANSLATION_MODEL_DIR = Path(os.getenv("TRANSLATION_MODEL_DIR") or BASE_DIR / "models" / "tilmash-ct2")

# ------------------------------------------------------------------ desk queue
# Requests on one page of the dashboard. The server filters, orders and counts all requests
# of the department and sends one page, so the page stays light however long the queue is.
QUEUE_PAGE_SIZE = 25

# ------------------------------------------------------------------ validation
MESSAGE_MAX = 4000
TEMPLATE_TITLE_MAX = 80
NAME_MAX = 100
EMAIL_MAX = 254
PROBLEM_MIN = 10
PROBLEM_MAX = 4000
SUBJECT_MAX = 120          # the subject line of a request
DETAILS_MAX = 1000         # optional supporting information: course, room, order number...
# Files in a conversation (app/attachments.py): PNG, JPG or PDF up to this size, and at most
# this many files in one request. Vercel takes requests of at most 4.5 MB, so there it is 4 MB.
ATTACHMENT_MAX_MB = int(os.getenv("ATTACHMENT_MAX_MB") or (4 if READ_ONLY_HOST else 5))
ATTACHMENTS_PER_REQUEST = int(os.getenv("ATTACHMENTS_PER_REQUEST") or 10)

# Students register with an address of these domains; a subdomain counts too
# (sdu.edu.kz lets in name@sdu.edu.kz and name@stu.sdu.edu.kz). Several domains are
# separated by commas. ALLOWED_EMAIL_DOMAINS= (empty) in .env lets in any address.
ALLOWED_EMAIL_DOMAINS = [
    domain.strip().lower().lstrip("@")
    for domain in os.getenv("ALLOWED_EMAIL_DOMAINS", "sdu.edu.kz").split(",")
    if domain.strip()
]

# A link for a forgotten password works once and only this long.
PASSWORD_RESET_MINUTES = 30

# Optional "Sign in with Google" (app/google_auth.py). The button appears only when both
# values are set; how to get them is described in the README. Only Google accounts of the
# domains above are let in.
GOOGLE_CLIENT_ID = (os.getenv("GOOGLE_CLIENT_ID") or "").strip()
GOOGLE_CLIENT_SECRET = (os.getenv("GOOGLE_CLIENT_SECRET") or "").strip()

# ----------------------------------------------------------------- rate limits
# (max requests, window in seconds) per client address
RATE_LIMITS = {
    "submit": (10, 60),
    "login": (10, 300),       # wrong passwords only: correct sign-ins are not counted
    "track": (60, 60),
    "classify": (60, 60),
    "reply": (20, 60),
    "suggest": (90, 60),      # suggestions are requested while the student is typing
    "register": (10, 600),    # new student accounts
    "forgot": (5, 600),       # links for a forgotten password
}
RATE_LIMIT_ENABLED = env_bool("RATE_LIMIT_ENABLED", True)

# ---------------------------------------------------------------------- AI part
# Below this confidence the request goes to manual review. When empty, the value
# chosen during training (stored with the model) is used.
CONFIDENCE_THRESHOLD = float(os.getenv("CONFIDENCE_THRESHOLD") or 0) or None

# Optional LLM (OpenAI). Without a key the site works on the local model only.
OPENAI_API_KEY = (os.getenv("OPENAI_API_KEY") or "").strip()
OPENAI_MODEL = (os.getenv("OPENAI_MODEL") or "gpt-5.6-luna").strip()
LLM_TIMEOUT_SECONDS = 12

# ----------------------------------------------------------------------- email
SMTP_HOST = os.getenv("SMTP_HOST") or "smtp.gmail.com"
SMTP_PORT = int(os.getenv("SMTP_PORT") or 465)
SMTP_SECURE = env_bool("SMTP_SECURE", True)
SMTP_USER = (os.getenv("SMTP_USER") or "").strip()
SMTP_PASS = (os.getenv("SMTP_PASS") or "").strip()
FROM_EMAIL = (os.getenv("FROM_EMAIL") or SMTP_USER).strip()
EMAIL_ENABLED = bool(SMTP_USER and SMTP_PASS)
# A new student account works after the link from a letter is opened (app/confirmations.py).
CONFIRMATION_HOURS = float(os.getenv("CONFIRMATION_HOURS") or 48)

# ----------------------------------------------------------------- departments
# The units of the university and the shared mailbox that gets their notifications.
# "Admin" is the mailbox of the help desk administration.
# (name, env variable with the email, default email)
DEPARTMENT_SEED = [
    ("Academic", "ACADEMIC_EMAIL", "academic@example.com"),
    ("Finance", "FINANCE_EMAIL", "finance@example.com"),
    ("IT", "IT_EMAIL", "it@example.com"),
    ("Student Affairs", "STUDENT_AFFAIRS_EMAIL", "studentaffairs@example.com"),
    ("Accommodation", "ACCOMMODATION_EMAIL", "accommodation@example.com"),
    ("Other", "OTHER_EMAIL", "student-support@example.com"),
    (ADMIN_NAME, "ADMIN_EMAIL", "helpdesk-admin@example.com"),
]

# -------------------------------------------------------------------- accounts
# Everybody who works at the desk signs in with a personal account (app/accounts.py).
PASSWORD_MIN = 8
PASSWORD_MAX = 128

# People for a demo: two in every department and one admin. They can sign in only
# while DEMO_MODE is on; their passwords are shown on the login page.
# (name, email = login, department or None for an admin, demo password)
DEMO_STAFF = [
    ("Gulnara Bekova", "gulnara@desk.example.com", "Academic", "Gulnara#2026"),
    ("Marat Iskakov", "marat@desk.example.com", "Academic", "Marat#2026"),
    ("Assel Dauletova", "assel@desk.example.com", "Finance", "Assel#2026"),
    ("Kairat Serikbayev", "kairat@desk.example.com", "Finance", "Kairat#2026"),
    ("Yerzhan Kuanyshev", "yerzhan@desk.example.com", "IT", "Yerzhan#2026"),
    ("Olga Sokolova", "olga@desk.example.com", "IT", "Olga#2026x"),
    ("Dinara Mukhametova", "dinara@desk.example.com", "Student Affairs", "Dinara#2026"),
    ("Viktor Pak", "viktor@desk.example.com", "Student Affairs", "Viktor#2026"),
    ("Zhanna Ospanova", "zhanna@desk.example.com", "Accommodation", "Zhanna#2026"),
    ("Bolat Zhunusov", "bolat@desk.example.com", "Accommodation", "Bolat#2026"),
    ("Laura Ermekova", "laura@desk.example.com", "Other", "Laura#2026"),
    ("Samat Aliyev", "samat@desk.example.com", "Other", "Samat#2026"),
    ("Aliya Nurlanova", "aliya@desk.example.com", None, "Aliya#2026"),
]

# Students for a demo, one per language. Like the demo staff they exist only while
# DEMO_MODE is on. (name, email = login, demo password)
DEMO_STUDENTS = [
    ("Asylzhan Bekov", "asylzhan@student.example.edu", "Asylzhan#2026"),
    ("Polina Orlova", "polina@student.example.edu", "Polina#2026"),
    ("David Brown", "david@student.example.edu", "David#2026"),
]

# Outside demo mode the first start creates one admin, who then adds everybody else.
# Without FIRST_ADMIN_PASSWORD a random password is printed once in the console.
FIRST_ADMIN_EMAIL = (os.getenv("FIRST_ADMIN_EMAIL") or "admin@example.com").strip().lower()
FIRST_ADMIN_PASSWORD = (os.getenv("FIRST_ADMIN_PASSWORD") or "").strip()


# Ready answers for staff, created on the first start. {name} = student's name,
# {code} = tracking code, {department} = the answering department.
# (language, title, text)
TEMPLATE_SEED = [
    ("en", "Working on it",
     "Hello {name},\n\nWe received your request and are already working on it. "
     "We will write to you here as soon as there is news.\n\n{department}"),
    ("en", "Need more details",
     "Hello {name},\n\nTo help you we need a bit more information. Please describe what exactly "
     "happens and when it started. A screenshot text or an error message helps a lot.\n\n{department}"),
    ("en", "Solved",
     "Hello {name},\n\nThe problem should be solved now. Please check and rate our answer on the "
     "tracking page. If something is still wrong, press \"The problem is not solved\".\n\n{department}"),
    ("en", "Come to the office",
     "Hello {name},\n\nThis question needs a personal visit. Please come to our office with your "
     "student ID and name your tracking code {code}.\n\n{department}"),
    ("ru", "Взяли в работу",
     "Здравствуйте, {name}!\n\nМы получили ваше обращение и уже работаем над ним. "
     "Как только будут новости, напишем здесь.\n\n{department}"),
    ("ru", "Нужны подробности",
     "Здравствуйте, {name}!\n\nЧтобы помочь, нам нужно немного больше информации. Опишите, пожалуйста, "
     "что именно происходит и когда это началось. Текст ошибки очень поможет.\n\n{department}"),
    ("ru", "Решено",
     "Здравствуйте, {name}!\n\nПроблема должна быть решена. Проверьте, пожалуйста, и оцените ответ на "
     "странице отслеживания. Если что-то не так, нажмите «Проблема не решена».\n\n{department}"),
    ("ru", "Подойдите в офис",
     "Здравствуйте, {name}!\n\nЭтот вопрос решается лично. Подойдите, пожалуйста, в наш офис со "
     "студенческим билетом и назовите код обращения {code}.\n\n{department}"),
    ("kk", "Жұмысқа алдық",
     "Сәлеметсіз бе, {name}!\n\nӨтінішіңізді алдық, қазір қарап жатырмыз. "
     "Жаңалық болса, осы жерге жазамыз.\n\n{department}"),
    ("kk", "Толығырақ мәлімет керек",
     "Сәлеметсіз бе, {name}!\n\nКөмектесу үшін бізге сәл көбірек мәлімет керек. Не болып жатқанын және "
     "қашан басталғанын жазып жіберіңізші. Қате мәтіні болса, тіпті жақсы.\n\n{department}"),
    ("kk", "Шешілді",
     "Сәлеметсіз бе, {name}!\n\nМәселе шешілген болуы керек. Тексеріп, бақылау бетінде жауабымызды "
     "бағалаңызшы. Егер әлі де дұрыс болмаса, «Мәселе шешілмеді» батырмасын басыңыз.\n\n{department}"),
    ("kk", "Кеңсеге келіңіз",
     "Сәлеметсіз бе, {name}!\n\nБұл мәселе жеке келуді қажет етеді. Студенттік билетіңізбен кеңсемізге "
     "келіп, өтініш кодын айтыңыз: {code}.\n\n{department}"),
]


def session_secret() -> str:
    """SESSION_SECRET from .env, otherwise a random secret kept in the database when it is Turso
    (every copy of the server on Vercel needs the same one), else in the data folder."""
    from_env = (os.getenv("SESSION_SECRET") or "").strip()
    if from_env and from_env != "change-this-to-a-long-random-string":
        return from_env
    if TURSO_DATABASE_URL:
        from app import turso
        return turso.shared_secret(TURSO_DATABASE_URL, TURSO_AUTH_TOKEN, "session", secrets.token_hex(32))
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    secret_file = DATA_DIR / ".session_secret"
    if not secret_file.exists():
        secret_file.write_text(secrets.token_hex(32), encoding="utf-8")
    return secret_file.read_text(encoding="utf-8").strip()
