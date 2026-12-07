"""Files in a conversation (task 3.3 of the audit): PNG, JPG or PDF up to 5 MB, kept outside
public/ and given out only to the people of the request."""

from contextlib import closing
from urllib.parse import quote

from fastapi.testclient import TestClient

from app import attachments, config, db, services
from app.main import app
from tests.conftest import become_student, demo_person, queue

PORTAL = "I can't log in to the student portal, the password reset link does not work"
PNG = b"\x89PNG\r\n\x1a\n" + bytes(200)
JPEG = b"\xff\xd8\xff\xe0" + bytes(200)
PDF = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n" + bytes(200)


def upload(client, url, data, name="Скриншот 1.PNG", **params):
    """What the page sends: the file as the body, its name encoded in a header."""
    return client.post(url, content=data, params=params,
                       headers={"X-File-Name": quote(name), "Content-Type": "application/octet-stream"})


def files_of(messages: list[dict]) -> list[dict]:
    return [message["file"] for message in messages if "file" in message]


def emails_about(client, login, words: str) -> list[dict]:
    login("Admin")
    return [mail for mail in client.get("/api/notifications").json() if words in mail["subject"]]


def test_a_screenshot_opens_only_for_the_people_of_the_request(client, submit, login):
    code = submit(PORTAL)["trackingCode"]
    sent = upload(client, f"/api/track/{code}/files", PNG)
    assert sent.status_code == 200, sent.text
    message = sent.json()["messages"][-1]
    assert message["author"] == "student" and message["body"] == "📎 Скриншот 1.png"
    file = message["file"]
    assert (file["name"], file["type"], file["size"]) == ("Скриншот 1.png", "image/png", len(PNG))

    opened = client.get(file["url"])                          # the student opens it in the browser
    assert opened.status_code == 200 and opened.content == PNG
    assert opened.headers["content-type"] == "image/png"
    assert opened.headers["content-disposition"].startswith("inline")

    # the file lies outside public/ under a random name (on Turso: in the database), and no
    # address but the checked one opens it
    with closing(db.connect()) as conn:
        stored = conn.execute("SELECT file_stored FROM messages WHERE file_stored IS NOT NULL").fetchone()[0]
    assert attachments.exists(stored)
    if not attachments.in_database():
        assert config.PUBLIC_DIR not in (attachments.folder() / stored).parents
    assert client.get(f"/attachments/{stored}").status_code == 404
    assert client.get(f"/{stored}").status_code == 404

    # the department of the request opens it, another department does not
    login("IT")
    request_id = queue(client)[0]["id"]
    for_staff = files_of(client.get(f"/api/department/requests/{request_id}/messages").json())[0]
    assert client.get(for_staff["url"]).content == PNG
    login("Finance")
    assert client.get(for_staff["url"]).status_code == 404

    # without signing in, or signed in as another student, the link does not open
    stranger = TestClient(app)
    assert stranger.get(file["url"]).status_code == 401
    become_student(stranger, "Other Student", "other@university.edu")
    assert stranger.get(file["url"]).status_code == 404


def test_only_png_jpg_and_pdf_up_to_the_limit(client, submit, monkeypatch):
    code = submit(PORTAL)["trackingCode"]
    url = f"/api/track/{code}/files"
    assert upload(client, url, JPEG, "photo.jpeg").json()["messages"][-1]["file"]["name"] == "photo.jpg"
    assert upload(client, url, PDF, "справка.pdf").status_code == 200

    # what a file is comes from its first bytes: a page with a picture's name stays a page
    fake = upload(client, url, b"<script>alert(1)</script>", "cat.png")
    assert fake.status_code == 400 and fake.json()["error"] == "Only PNG, JPG and PDF files can be attached."
    gif = client.post(url, content=b"GIF89a" + bytes(50), headers={"X-File-Name": "a.gif", "X-Language": "ru"})
    assert gif.json()["error"] == "Можно прикрепить только файлы PNG, JPG и PDF."

    too_big = upload(client, url, PNG + bytes(config.ATTACHMENT_MAX_MB * 1024 * 1024))
    assert too_big.status_code == 413 and too_big.json()["error"] == "The file is larger than 5 MB."
    assert upload(client, url, b"").json()["error"] == "The file is empty."
    # without the name header it is not an upload of the page (another site can not send one)
    assert client.post(url, content=PNG).json()["error"] == "Choose a file to attach."

    monkeypatch.setattr(config, "ATTACHMENTS_PER_REQUEST", 2)
    assert upload(client, url, PNG).json()["error"] == "A request can have at most 2 files."
    tracked = client.get(f"/api/track/{code}").json()
    assert [file["name"] for file in files_of(tracked["messages"])] == ["photo.jpg", "справка.pdf"]


def test_a_file_from_the_student_ends_the_waiting(client, submit, login):
    code = submit(PORTAL)["trackingCode"]
    login("IT")
    request_id = queue(client)[0]["id"]
    client.post(f"/api/department/requests/{request_id}/messages",
                json={"body": "Please send a screenshot of the error.", "then": "wait"})

    tracked = upload(client, f"/api/track/{code}/files", PNG).json()
    assert tracked["status"] == "In Progress" and not tracked["waitingForStudent"]
    assert "The student attached a file" in [event["message"] for event in tracked["events"]]
    assert queue(client)[0]["awaitingStaff"]                     # the desk sees that the student answered
    # the department mailbox and the owner of the request (who asked) get the email, once each
    recipients = [mail["recipient"] for mail in emails_about(client, login, "The student answered")]
    assert demo_person("IT")["email"] in recipients and len(recipients) == len(set(recipients)) == 2


def test_one_answer_with_files_is_one_email(client, submit, login):
    code = submit(PORTAL)["trackingCode"]
    client.post(f"/api/track/{code}/messages", json={"body": "The error is on the screenshot and in the log."})
    upload(client, f"/api/track/{code}/files", PNG, quiet=1)
    upload(client, f"/api/track/{code}/files", PDF, "log.pdf", quiet=1)
    assert len(emails_about(client, login, "The student answered")) == 1


def test_staff_attach_files_to_answers_and_to_notes(client, submit, login):
    code = submit(PORTAL)["trackingCode"]
    login("IT")
    request_id = queue(client)[0]["id"]
    url = f"/api/department/requests/{request_id}/files"
    assert upload(client, url, PDF, "Инструкция.pdf", then="resolve").status_code == 200
    note = upload(client, url, PNG, "logs.png", internal=1).json()
    assert [file["name"] for file in files_of(note["messages"])] == ["Инструкция.pdf", "logs.png"]

    tracked = client.get(f"/api/track/{code}").json()
    assert tracked["status"] == "Resolved"                     # "then" works as with a text answer
    assert [file["name"] for file in files_of(tracked["messages"])] == ["Инструкция.pdf"]
    assert client.get(files_of(tracked["messages"])[0]["url"]).headers["content-type"] == "application/pdf"
    assert len(emails_about(client, login, "New answer")) == 1

    # the file of an internal note is not given to the student, even by a guessed address
    note_id = files_of(note["messages"])[1]["url"].rsplit("/", 1)[1]
    assert client.get(f"/api/track/{code}/files/{note_id}").status_code == 404


def test_files_go_with_the_personal_data(client, submit):
    code = submit(PORTAL)["trackingCode"]
    upload(client, f"/api/track/{code}/files", PNG)
    with closing(db.connect()) as conn:
        stored = conn.execute("SELECT file_stored FROM messages WHERE file_stored IS NOT NULL").fetchone()[0]
        conn.execute("UPDATE requests SET status = 'Resolved', resolved_at = '2020-01-01T00:00:00Z'")
        conn.commit()
    assert attachments.exists(stored)
    assert services.remove_old_personal_data() == 1
    assert not attachments.exists(stored)


def test_file_names_are_cleaned():
    assert attachments.clean_name("C:\\Users\\me\\Скриншот 1.PNG", ".png") == "Скриншот 1.png"
    assert attachments.clean_name("../../etc/passwd", ".pdf") == "passwd.pdf"
    assert attachments.clean_name('re<po>rt:"1".pdf', ".pdf") == "report1.pdf"
    assert attachments.clean_name("", ".jpg") == "file.jpg"
    assert attachments.clean_name("x" * 300 + ".png", ".png") == "x" * 80 + ".png"


def test_a_file_does_not_explain_an_unclear_text(client):
    become_student(client)
    sent = client.post("/api/requests", json={"subject": "help", "problem": "fjdkslaieurhgnvbcmxzpq",
                                              "sendUnclear": True}).json()
    assert sent["unclear"] and sent["waitingForStudent"]
    tracked = upload(client, f"/api/track/{sent['trackingCode']}/files", PNG).json()
    assert tracked["unclear"] and tracked["waitingForStudent"]          # still waiting for words
    assert [file["name"] for file in files_of(tracked["messages"])] == ["Скриншот 1.png"]
