"""The site in English, Russian and Kazakh.

Every text of the pages (public/*.html and the t()/tn() texts of public/*.js) has a translation in
public/lang/ru.js and public/lang/kk.js; every text the server writes for people has one in
app/i18n.py. The server answers in the language of the page (the X-Language header) and writes to
the student in the language of the page the request was sent from.
The Kazakh texts still have to be checked by a native speaker."""

import ast
import json
import re
from collections import Counter
from contextlib import closing
from datetime import timedelta
from html.parser import HTMLParser
from pathlib import Path

import pytest

from app import config, db, i18n, routing, services
from tests.conftest import become_student, queue

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "public"
TRANSLATED = ("ru", "kk")
PLACEHOLDER = re.compile(r"\{(\w+)\}")
# the same in every language: the name of the site, signs, examples of addresses and the
# numbers of the scenarios in the user stories
SAME_IN_EVERY_LANGUAGE = {"Helping Desk", "?", "–", ".", "name@university.edu", "student@university.edu",
                          "HD-XXXXX-XXXXX", "US7-1", "US7-2", "US7-3"}
PORTAL = "I can't log in to the student portal, the password reset link does not work"
STUDENT = "student@university.edu"


# ------------------------------------------------------------- texts of the pages
class PageTexts(HTMLParser):
    """The texts translatePage() in public/common.js looks up: every text outside scripts and
    styles with its spaces squeezed, and the placeholder, aria-label and title of every element."""

    def __init__(self):
        super().__init__()
        self.texts, self.in_script = [], 0

    def handle_starttag(self, tag, attrs):
        self.in_script += tag in ("script", "style")
        self.texts += [value for name, value in attrs if name in ("placeholder", "aria-label", "title") and value]

    def handle_endtag(self, tag):
        self.in_script -= tag in ("script", "style")

    def handle_data(self, data):
        text = " ".join(data.split())
        if text and not self.in_script:
            self.texts.append(text)


LITERAL = r'"((?:[^"\\]|\\.)*)"'


def scripts() -> dict[str, str]:
    """The scripts of the pages without their comments (a comment may show how t() is used)."""
    found = {}
    for script in sorted(PUBLIC.glob("*.js")):
        source = re.sub(r"/\*.*?\*/", "", script.read_text(encoding="utf-8"), flags=re.S)
        found[script.name] = re.sub(r"(^|\s)//[^\n]*", r"\1", source)
    return found


def number_texts() -> set[str]:
    """The texts with a number: tn("{n} request", "{n} requests", n) is looked up by its second text."""
    return {json.loads(f'"{match.group(2)}"') for source in scripts().values()
            for match in re.finditer(r"(?<![\w.])tn\(\s*" + LITERAL + r"\s*,\s*" + LITERAL, source)}


def page_texts() -> dict[str, str]:
    """Every text of the pages that needs a translation -> the file it was found in."""
    found = {}
    for page in sorted(PUBLIC.glob("*.html")):
        parser = PageTexts()
        parser.feed(page.read_text(encoding="utf-8"))
        for text in parser.texts:
            found.setdefault(text, page.name)
    for name, source in scripts().items():
        for match in re.finditer(r"(?<![\w.])t\(\s*" + LITERAL, source):
            found.setdefault(json.loads(f'"{match.group(1)}"'), name)
    for text in number_texts():
        found.setdefault(text, "tn()")
    return {text: where for text, where in found.items() if text not in SAME_IN_EVERY_LANGUAGE}


def no_twice(pairs: list[tuple]) -> dict:
    twice = [key for key, count in Counter(key for key, _ in pairs).items() if count > 1]
    assert not twice, f"translated twice: {twice}"
    return dict(pairs)


def dictionary(language: str) -> dict:
    """public/lang/<language>.js read the way the browser reads it: the object after
    "window.TRANSLATIONS.<language> =", turned into JSON (comments out, names in quotes)."""
    source = (PUBLIC / "lang" / f"{language}.js").read_text(encoding="utf-8")
    i = source.index("{", source.index(f"window.TRANSLATIONS.{language} ="))
    out = []
    while source[i] != ";":
        if source[i] == '"':
            end = i + 1
            while source[end] != '"':
                end += 2 if source[end] == "\\" else 1
            out.append(source[i:end + 1])
            i = end + 1
        elif source.startswith("//", i):
            i = source.index("\n", i)
        elif source.startswith("/*", i):
            i = source.index("*/", i) + 2
        elif source[i].isalpha():
            end = i
            while source[end].isalnum() or source[end] == "_":
                end += 1
            out.append(f'"{source[i:end]}"')
            i = end
        else:
            if source[i] in "}]":            # JSON allows no comma before the end
                while out[-1].isspace():
                    out.pop()
                if out[-1] == ",":
                    out.pop()
            out.append(source[i])
            i += 1
    return json.loads("".join(out), object_pairs_hook=no_twice)


@pytest.mark.parametrize("language", TRANSLATED)
def test_every_text_of_the_pages_is_translated(language):
    translations = dictionary(language)["texts"]
    missing = [f"{where}: {text}" for text, where in page_texts().items() if text not in translations]
    assert missing == [], f"add these texts to public/lang/{language}.js"


@pytest.mark.parametrize("language", TRANSLATED)
def test_no_translation_is_left_over(language):
    """A translation whose English text is not on the pages any more: the text was changed there,
    and the page shows the new text in English until the translation is changed too."""
    texts = page_texts()
    assert [text for text in dictionary(language)["texts"] if text not in texts] == []


@pytest.mark.parametrize("language", TRANSLATED)
def test_translations_keep_the_placeholders(language):
    wrong = []
    for text, translated in dictionary(language)["texts"].items():
        for form in [translated] if isinstance(translated, str) else translated.values():
            if Counter(PLACEHOLDER.findall(form)) != Counter(PLACEHOLDER.findall(text)):
                wrong.append(f"{text} -> {form}")
    assert wrong == []


def test_texts_with_a_number_have_the_right_forms():
    """Russian: 1 обращение, 2 обращения, 5 обращений - three forms for every text with a number.
    Kazakh: one form after a number."""
    russian, kazakh = dictionary("ru")["texts"], dictionary("kk")["texts"]
    assert {text for text, value in russian.items() if not isinstance(value, str)} == number_texts()
    assert all(set(russian[text]) == {"one", "few", "many"} for text in number_texts())
    assert all(isinstance(value, str) for value in kazakh.values())


@pytest.mark.parametrize("language", TRANSLATED)
def test_pages_and_server_use_the_same_names(language):
    """A status, priority, category, department or urgency signal reads the same on the pages
    (public/lang) and in the texts of the server (app/i18n.py)."""
    names = dictionary(language)["names"]
    for kind, values in i18n.NAMES.items():
        assert names[kind] == {value: translated[language] for value, translated in values.items()}, kind
    assert names["workflow"] == {flow["label"]: i18n.TEXTS[flow["label"]][language]
                                 for flow in config.WORKFLOWS.values()}
    assert set(names["language"]) == set(config.LANGUAGES.values()) | {"Language not recognised"}


def test_every_name_has_a_translation():
    lists = {"status": config.STATUSES, "priority": config.PRIORITIES, "category": config.CATEGORIES,
             "department": list(routing.DEFAULT_LABELS.values())}
    for kind, values in lists.items():
        assert set(i18n.NAMES[kind]) == set(values), kind


def test_every_page_loads_the_translations_before_its_scripts():
    for page in sorted(PUBLIC.glob("*.html")):
        loaded = re.findall(r'<script src="([^"]+)"', page.read_text(encoding="utf-8"))
        assert loaded.index("/lang/ru.js") < loaded.index("/common.js"), page.name
        assert loaded.index("/lang/kk.js") < loaded.index("/common.js"), page.name


# -------------------------------------------------------------- texts of the server
def server_texts() -> list[tuple[str, str, str]]:
    """The English texts the server writes for people, as (where, function, text): error messages,
    the lines of a history and the templates given to i18n.tr(). A {value} inside an f-string
    becomes "X", the way such a line looks once it is written."""
    found = []
    for path in sorted((ROOT / "app").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            function = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            arguments = {"HTTPException": [word.value for word in node.keywords if word.arg == "detail"],
                         "ValueError": node.args[:1], "clean_name": node.args[1:2], "clean_text": node.args[1:2],
                         "add_event": node.args[3:5], "tr": node.args[1:2]}.get(function, [])
            for argument in arguments:
                if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                    text = argument.value
                elif isinstance(argument, ast.JoinedStr):
                    text = "".join(part.value if isinstance(part, ast.Constant) else "X" for part in argument.values)
                else:
                    continue
                found.append((f"{path.relative_to(ROOT)}:{node.lineno}", function, text))
    return found


def test_every_text_of_the_server_is_translated():
    texts = server_texts()
    assert len(texts) > 100                  # the search above still finds the texts
    missing = []
    for where, function, text in texts:
        for language in TRANSLATED:
            known = (language in i18n.TEXTS.get(text, {}) if function == "tr"
                     else i18n.translate(text, language) != text)
            if not known:
                missing.append(f"{where} {language}: {text}")
    assert missing == [], "add these texts to TEXTS in app/i18n.py"


def test_lines_with_names_inside_are_recognised():
    assert i18n.translate("Sent to IT", "ru") == "Передано: IT-отдел"
    assert i18n.translate("Sent to IT", "kk") == "Жіберілді: IT бөлімі"
    assert i18n.translate("Sent to Student Support to check which department should handle it", "ru") == \
        "Передано на ручную проверку: Служба поддержки студентов"
    assert i18n.translate("Moved from IT to Finance", "ru") == "Перенесено: IT-отдел → Финансовый отдел"
    assert i18n.translate("AI triage: Finance (87% confident), priority High - safety risk, sensitive case", "ru") == \
        "Разбор ИИ: Финансы (уверенность 87%), приоритет Высокий — угроза безопасности, деликатная ситуация"
    assert i18n.translate("Free again: the account of Aida Test was switched off", "kk") == \
        "Қайта бос: Aida Test аккаунты өшірілді"
    # a department renamed by an admin keeps the name the admin typed
    assert i18n.translate("Sent to IT Support", "ru") == "Передано: IT Support"
    # unknown texts and English stay as they are
    assert i18n.translate("A text nobody translated", "kk") == "A text nobody translated"
    assert i18n.translate("Sent to IT", "en") == "Sent to IT"


def test_every_line_of_a_history_is_translated(client, submit, login):
    """A request goes through the usual steps; every line of its history comes back in Russian
    and Kazakh, and so do the names of the automatic writers."""
    code = submit(PORTAL)["trackingCode"]
    login("IT")
    request_id = queue(client)[0]["id"]
    for change in ({"status": "In Progress"}, {"priority": "Urgent"}):
        assert client.patch(f"/api/department/requests/{request_id}", json=change).status_code == 200
    for message in ({"body": "Which browser do you use?", "then": "wait"}, {"body": "Logs checked", "internal": True}):
        assert client.post(f"/api/department/requests/{request_id}/messages", json=message).status_code == 200
    assert client.post(f"/api/track/{code}/messages", json={"body": "Chrome"}).status_code == 200
    client.post(f"/api/department/requests/{request_id}/messages", json={"body": "Fixed.", "then": "resolve"})
    assert client.post(f"/api/track/{code}/rating", json={"rating": 4}).status_code == 200
    assert client.post(f"/api/track/{code}/reopen", json={"body": "Still broken"}).status_code == 200
    login("Admin")
    assert client.patch(f"/api/department/requests/{request_id}", json={"department": "Finance"}).status_code == 200
    services.escalate_overdue(now=db.utcnow() + timedelta(days=30))

    with closing(db.connect()) as conn:
        events = conn.execute("SELECT actor, message FROM request_events WHERE request_id = ?",
                              (request_id,)).fetchall()
    assert len(events) >= 15
    for language in TRANSLATED:
        assert [e["message"] for e in events if i18n.translate(e["message"], language) == e["message"]] == []
        writers = {e["actor"] for e in events} & {"Student", "AI", "System"}
        assert writers and all(i18n.translate(writer, language) != writer for writer in writers)


def test_the_history_comes_in_the_language_of_the_page(client, submit, login):
    code = submit(PORTAL)["trackingCode"]
    assert client.get(f"/api/track/{code}").json()["events"][0]["message"] == "Request submitted"
    tracked = client.get(f"/api/track/{code}", headers={"X-Language": "ru"}).json()
    assert tracked["events"][0]["message"] == "Обращение отправлено"
    assert tracked["events"][1]["message"] == "Передано: IT-отдел"

    login("IT")
    request_id = queue(client)[0]["id"]
    history = client.get(f"/api/department/requests/{request_id}/events", headers={"X-Language": "kk"}).json()
    assert (history[0]["actor"], history[0]["message"]) == ("Студент", "Өтініш жіберілді")
    assert history[1]["actor"] == "ЖИ" and history[1]["message"].startswith("ЖИ талдауы: IT (сенімділік ")


def test_errors_come_in_the_language_of_the_page(client):
    wrong = {"email": "nobody@university.edu", "password": "not the password"}
    for language, error in (("en", "Incorrect email or password."), ("ru", "Неверная почта или пароль."),
                            ("kk", "Пошта немесе құпия сөз қате.")):
        answer = client.post("/api/student/login", json=wrong, headers={"X-Language": language})
        assert answer.status_code == 401 and answer.json()["error"] == error

    become_student(client)
    no_subject = client.post("/api/requests", json={"problem": PORTAL}, headers={"X-Language": "ru"})
    assert no_subject.json() == {"error": "Заполните поле: Тема.", "field": "subject"}
    empty = client.post("/api/requests", json={"subject": "Help", "problem": "   "}, headers={"X-Language": "kk"})
    assert empty.json() == {"error": "Мәселеңізді сипаттаңыз.", "field": "problem"}
    mashing = client.post("/api/requests", json={"subject": "Help", "problem": "ngkjekjjgdlknfgdkf"},
                          headers={"X-Language": "ru"})
    assert mashing.json()["error"] == i18n.TEXTS[config.UNCLEAR_TEXT_ERROR]["ru"]
    assert client.get("/api/nothing/here", headers={"X-Language": "kk"}).json() == {"error": "Табылмады."}
    # a language the site does not have: English
    assert client.get("/api/nothing/here", headers={"X-Language": "de"}).json() == {"error": "Not found."}


def test_the_automatic_question_is_in_the_language_of_the_page(client):
    become_student(client, name="Aida Test")
    sent = client.post("/api/requests", json={"subject": "Help", "problem": "ngkjekjjgdlknfgdkf", "sendUnclear": True},
                       headers={"X-Language": "ru"}).json()
    question = sent["messages"][0]
    assert question["name"] == "Helping Desk (автоматическое сообщение)"
    assert question["body"].startswith("Здравствуйте, Aida Test! Мы не поняли описание вашего обращения")
    # the same question read from an English page keeps its text but names the writer in English
    english = client.get(f"/api/track/{sent['trackingCode']}").json()["messages"][0]
    assert english["name"] == services.AUTOMATIC and english["body"] == question["body"]


def test_emails_to_the_student_are_in_the_language_of_the_page(client, login):
    become_student(client, name="Aida Test")
    sent = client.post("/api/requests", json={"subject": "Portal", "problem": PORTAL},
                       headers={"X-Language": "kk"}).json()
    login("IT")
    request_id = queue(client)[0]["id"]
    # the desk works in English; the answer still reaches the student in Kazakh
    client.post(f"/api/department/requests/{request_id}/messages", json={"body": "Please try again."})

    with closing(db.connect()) as conn:
        mails = conn.execute("SELECT recipient, subject, body FROM notifications ORDER BY id").fetchall()
    # the letter that confirmed the new account is not about the request (tests/test_confirmation.py)
    to_student = [mail for mail in mails if mail["recipient"] == STUDENT and "Confirm your email" not in mail["subject"]]
    assert [mail["subject"] for mail in to_student] == [
        f"[Helping Desk] Өтінішіңіз қабылданды ({sent['trackingCode']})",
        f"[Helping Desk] {sent['trackingCode']} өтінішіңізге жаңа жауап"]
    assert all(mail["body"].startswith("Сәлеметсіз бе, Aida Test!") for mail in to_student)
    assert "жіберілді: IT бөлімі." in to_student[0]["body"] and "Please try again." in to_student[1]["body"]
    # the emails to the departments stay in English
    assert all(mail["subject"].startswith("[Helping Desk] New") for mail in mails if mail["recipient"] != STUDENT)


def test_the_model_page_describes_the_workflows_in_the_language_of_the_page(client, login):
    login("IT")
    english, kazakh = (client.get("/api/model", headers={"X-Language": language}).json() for language in ("en", "kk"))
    assert {flow["label"] for flow in kazakh["workflows"].values()} == \
        {"Қалыпты", "Шұғыл эскалация", "Қолмен тексеру", "Түсініксіз мәтін"}
    for key, flow in kazakh["workflows"].items():
        assert flow["description"] != english["workflows"][key]["description"]
        assert all(a != b for a, b in zip(flow["actions"], english["workflows"][key]["actions"]))
    assert all(rule["when"] != before["when"] and rule["then"] != before["then"]
               for rule, before in zip(kazakh["automations"], english["automations"]))
