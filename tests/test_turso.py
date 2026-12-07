"""Turso, the database of the site on Vercel (app/turso.py).

On Vercel the disk is emptied at every restart, so the data, the files of conversations and the
key of the sign-in cookies live in Turso. These tests use a stand-in for Turso
(tests/turso_server.py): its HTTP API in front of an SQLite file. TEST_WITH_TURSO=1 also runs
every other test against it (tests/conftest.py)."""

import json
import sqlite3
import subprocess
import sys
import textwrap
import threading
import time
from contextlib import closing

import pytest

from app import attachments, config, db, turso
from scripts import seed_demo
from tests.test_vercel import ROOT, vercel
from tests.turso_server import TursoServer


@pytest.fixture()
def server(tmp_path):
    started = TursoServer(tmp_path / "turso.sqlite3").start()
    yield started
    started.stop()


@pytest.fixture()
def site_on_turso(server, monkeypatch):
    """The site's database is a new, empty Turso."""
    monkeypatch.setattr(config, "TURSO_DATABASE_URL", server.url)
    monkeypatch.setattr(config, "TURSO_AUTH_TOKEN", server.token)
    return server


def connect(server: TursoServer) -> turso.Connection:
    return turso.Connection(server.url, server.token)


# ------------------------------------------------------------------ the connection
def test_the_connection_answers_like_sqlite3(server):
    with closing(connect(server)) as conn:
        conn.executescript("""
            CREATE TABLE people (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, score REAL,
                                 photo BLOB, note TEXT);  -- a comment; with a semicolon
            CREATE TABLE visits (id INTEGER PRIMARY KEY, person_id INTEGER NOT NULL
                                 REFERENCES people (id) ON DELETE CASCADE);
        """)
        first = conn.execute("INSERT INTO people (name, score, photo, note) VALUES (?, ?, ?, ?)",
                             ("Aigerim", 4.5, b"\x00\xffab", None))
        assert (first.lastrowid, first.rowcount) == (1, 1)
        conn.execute("INSERT INTO people (name, score, note) VALUES (:name, :score, :note)",
                     {"name": "Daniyar", "score": 3, "note": "it's; fine"})
        assert conn.executemany("INSERT INTO visits (person_id) VALUES (?)", [(1,), (1,), (2,)]).rowcount == 3
        conn.commit()

        cursor = conn.execute("SELECT * FROM people ORDER BY id")
        assert cursor.rowcount == -1 and [column[0] for column in cursor.description][:2] == ["id", "name"]
        aigerim, daniyar = cursor.fetchall()
        assert aigerim["NAME"] == aigerim["name"] == aigerim[1] == "Aigerim"     # any case, or a number
        assert (aigerim["score"], aigerim["photo"], aigerim["note"]) == (4.5, b"\x00\xffab", None)
        assert dict(zip(daniyar.keys(), daniyar)) == {"id": 2, "name": "Daniyar", "score": 3,
                                                      "photo": None, "note": "it's; fine"}
        with pytest.raises(IndexError):
            aigerim["age"]
        name, = conn.execute("SELECT name FROM people WHERE id = ?", (2,)).fetchone()
        assert name == "Daniyar"
        assert conn.execute("SELECT name FROM people WHERE id = 99").fetchone() is None
        # foreign keys are on, as for the file
        conn.execute("DELETE FROM people WHERE id = 1")
        conn.commit()
        assert conn.execute("SELECT COUNT(*) FROM visits").fetchone()[0] == 1
        # a file of every size comes back as it was (base64 in the HTTP API)
        for size in range(5):
            conn.execute("UPDATE people SET photo = ? WHERE id = 2", (bytes(range(size)),))
            assert conn.execute("SELECT photo FROM people WHERE id = 2").fetchone()[0] == bytes(range(size))
        conn.commit()


def test_only_a_committed_transaction_is_kept(server):
    with closing(connect(server)) as conn:
        conn.execute("CREATE TABLE notes (text TEXT)")
        conn.execute("INSERT INTO notes VALUES ('kept')")
        assert conn.in_transaction
        conn.commit()
        conn.execute("INSERT INTO notes VALUES ('rolled back')")
        conn.rollback()
        conn.execute("INSERT INTO notes VALUES ('closed without commit')")
    with closing(connect(server)) as conn, conn:          # `with conn:` commits, as in sqlite3
        conn.execute("INSERT INTO notes VALUES ('with')")
    with closing(connect(server)) as conn:
        assert [row[0] for row in conn.execute("SELECT text FROM notes")] == ["kept", "with"]


def test_errors_are_the_errors_of_sqlite3(server, tmp_path):
    with closing(connect(server)) as conn:
        conn.execute("CREATE TABLE codes (code TEXT PRIMARY KEY)")
        conn.execute("INSERT INTO codes VALUES ('HD-1')")
        with pytest.raises(sqlite3.IntegrityError):          # the site tries again with a new code
            conn.execute("INSERT INTO codes VALUES ('HD-1')")
        conn.execute("INSERT INTO codes VALUES ('HD-2')")    # the transaction goes on
        conn.commit()
        assert conn.execute("SELECT COUNT(*) FROM codes").fetchone()[0] == 2
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("SELECT * FROM no_such_table")
    with pytest.raises(sqlite3.OperationalError, match="HTTP 401"):
        turso.Connection(server.url, "a wrong token").execute("SELECT 1")
    stopped = TursoServer(tmp_path / "stopped.sqlite3").start()
    stopped.stop()
    with pytest.raises(sqlite3.OperationalError, match="can not be reached"):
        turso.Connection(stopped.url, stopped.token).execute("SELECT 1")


def test_a_write_waits_while_another_transaction_writes(tmp_path):
    """Turso answers SQLITE_BUSY while another transaction writes: the write is tried again."""
    server = TursoServer(tmp_path / "busy.sqlite3", busy_timeout=0).start()
    try:
        with closing(connect(server)) as first, closing(connect(server)) as second:
            first.execute("CREATE TABLE log (text TEXT)")
            first.execute("INSERT INTO log VALUES ('first')")          # holds the database
            done = []

            def write_second() -> None:
                second.execute("INSERT INTO log VALUES ('second')")
                second.commit()
                done.append(True)

            thread = threading.Thread(target=write_second)
            thread.start()
            time.sleep(0.3)
            assert not done                                   # still waiting
            first.commit()
            thread.join(timeout=10)
            assert done
            assert [row[0] for row in first.execute("SELECT text FROM log")] == ["first", "second"]
    finally:
        server.stop()


def test_addresses_and_scripts():
    assert turso.http_address("libsql://helping-desk-team.turso.io") == "https://helping-desk-team.turso.io"
    assert turso.http_address(" https://db.example.io/ ") == "https://db.example.io"
    assert turso.first_word("  -- why\n/* note */ insert into t values (1)") == "INSERT"
    # a semicolon in a string or a comment does not end a statement
    assert turso.split_script("CREATE TABLE a (x TEXT DEFAULT ';'); -- one; two\nDROP TABLE a;") == [
        "CREATE TABLE a (x TEXT DEFAULT ';'); -- one; two", "DROP TABLE a;"]


# ------------------------------------------------------------------ the site on Turso
def test_two_servers_starting_at_once_on_an_empty_database(site_on_turso):
    """Vercel may start two copies of the server for the first visitors."""
    problems = []

    def start() -> None:
        try:
            db.init_db()
        except Exception as problem:          # pragma: no cover - shown by the assert below
            problems.append(problem)

    threads = [threading.Thread(target=start) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert problems == []
    with closing(db.connect()) as conn:
        staff = [row["email"] for row in conn.execute("SELECT email FROM staff")]
        departments = conn.execute("SELECT COUNT(*) FROM departments").fetchone()[0]
        templates = conn.execute("SELECT COUNT(*) FROM reply_templates").fetchone()[0]
        locks = conn.execute("SELECT COUNT(*) FROM start_lock").fetchone()[0]
    assert sorted(staff) == sorted(email for _, email, *_ in config.DEMO_STAFF)
    assert departments == len(config.DEPARTMENT_SEED)
    assert templates == len(config.TEMPLATE_SEED)             # the ready answers once, not twice
    assert locks == 0


def test_files_are_kept_in_turso_in_parts(site_on_turso):
    db.init_db()
    data = b"%PDF-1.4\n" + bytes(range(256)) * 5000                # about 1.2 MB: three parts
    stored = attachments.save(data, ".pdf")
    assert not attachments.folder().joinpath(stored).exists()      # not on the disk
    with closing(db.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM file_parts WHERE stored = ?", (stored,)).fetchone()[0] == 3
    assert attachments.read(stored) == data and attachments.exists(stored)
    with closing(db.connect()) as conn:                             # the file goes with the transaction
        attachments.remove(stored, conn)
        conn.rollback()
    assert attachments.exists(stored)
    with closing(db.connect()) as conn:
        attachments.remove(stored, conn)
        conn.commit()
    assert not attachments.exists(stored) and attachments.read(stored) is None


def test_the_key_of_the_cookies_is_shared(server):
    first = turso.shared_secret(server.url, server.token, "session", "made by the first copy")
    second = turso.shared_secret(server.url, server.token, "session", "made by the second copy")
    assert first == second == "made by the first copy"


def test_the_demo_data_goes_to_turso_once_and_can_be_added_again(site_on_turso):
    assert seed_demo.seed_if_empty()
    with closing(db.connect()) as conn:
        demo = conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0]
        articles = conn.execute("SELECT COUNT(*) FROM faq_articles").fetchone()[0]
        conn.execute("UPDATE requests SET is_demo = 0, name = 'A real student' WHERE id = 1")
        conn.commit()
    assert demo > 200 and articles == 36
    # thousands of rows went in one short transaction, in a few HTTP requests
    assert site_on_turso.longest_transaction < 5
    assert not seed_demo.seed_if_empty()                           # not twice

    seed_demo.seed(reset=True)                                     # what --reset does
    with closing(db.connect()) as conn:                            # new demo requests, the real one stays
        assert conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0] == demo + 1
        assert conn.execute("SELECT name FROM requests WHERE id = 1").fetchone()[0] == "A real student"
        assert conn.execute("SELECT COUNT(*) FROM faq_articles").fetchone()[0] == 36
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_the_data_the_files_and_the_sign_in_stay_after_a_restart(server, tmp_path):
    """The point of Turso: Vercel restarts the server with an empty disk, nothing is lost."""
    before = textwrap.dedent("""
        import json
        from fastapi.testclient import TestClient
        from app import config, db
        from app.main import app

        name, email, password = config.DEMO_STUDENTS[2]
        with TestClient(app, base_url=config.BASE_URL) as client:
            articles = client.get("/api/faq").json()["articles"]
            client.post("/api/student/login", json={"email": email, "password": password})
            code = client.post("/api/requests", json={"subject": "Portal login", "problem":
                "I can't log in to the student portal, the password reset link does not work"}).json()["trackingCode"]
            sent = client.post(f"/api/track/{code}/files", content=b"\\x89PNG\\r\\n\\x1a\\n" + bytes(300),
                               headers={"X-File-Name": "screen.png", "Content-Type": "application/octet-stream"})
            mine = client.get("/api/student/requests").json()
            cookie = client.cookies.get("helpdesk_session")
        from contextlib import closing
        with closing(db.connect()) as conn:
            total = conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0]
        print(json.dumps({"articles": len(articles), "code": code, "file": sent.json()["messages"][-1]["file"]["url"],
                          "mine": len(mine), "cookie": cookie, "total": total,
                          "disk": config.DB_PATH.exists() or (config.DATA_DIR / ".session_secret").exists()}))
    """)
    after = textwrap.dedent("""
        import json, sys
        from contextlib import closing
        from fastapi.testclient import TestClient
        from app import config, db
        from app.main import app

        was = json.loads(sys.argv[1])
        with TestClient(app, base_url=config.BASE_URL) as client:
            client.cookies.set("helpdesk_session", was["cookie"])
            me = client.get("/api/student/me")
            mine = [request["trackingCode"] for request in client.get("/api/student/requests").json()]
            file = client.get(was["file"])
            articles = client.get("/api/faq").json()["articles"]
        with closing(db.connect()) as conn:
            total = conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0]
        print(json.dumps({"me": me.status_code, "found": was["code"] in mine, "mine": len(mine),
                          "file": file.status_code, "bytes": len(file.content), "png": file.content[:4] == b"\\x89PNG",
                          "articles": len(articles), "total": total, "disk": config.DB_PATH.exists()}))
    """)

    def start(script: str, temp_name: str, *arguments: str) -> dict:
        temp = tmp_path / temp_name                              # the disk is empty at every start
        temp.mkdir()
        env = vercel(temp, DEMO_MODE="true", AUTOMATIONS_IN_BACKGROUND="false",
                     TURSO_DATABASE_URL=server.url, TURSO_AUTH_TOKEN=server.token)
        done = subprocess.run([sys.executable, "-c", script, *arguments], cwd=ROOT, env=env,
                              capture_output=True, text=True, timeout=600)
        assert done.returncode == 0, done.stderr[-3000:]
        return json.loads(done.stdout.strip().splitlines()[-1])

    first = start(before, "first-start")
    assert first["articles"] == 36 and first["mine"] > 1 and first["total"] > 200
    assert first["file"] and first["cookie"] and not first["disk"]

    second = start(after, "second-start", json.dumps(first))
    assert second["me"] == 200                         # still signed in: the key of the cookies is in Turso
    assert second["found"] and second["mine"] == first["mine"]
    assert (second["file"], second["bytes"], second["png"]) == (200, 308, True)
    assert second["articles"] == 36
    assert second["total"] == first["total"]           # the demo data was not added a second time
    assert not second["disk"]
