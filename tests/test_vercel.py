"""Defect D-16: the site on Vercel (vercel.com).

On Vercel the project folder is read-only: only the temporary folder can be written, and it is
emptied whenever Vercel starts a new copy of the server. Vercel sets VERCEL=1 and gives the
address of the project without https:// (VERCEL_PROJECT_PRODUCTION_URL)."""

import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# What GitHub and Vercel do not have (.gitignore) and what the site does not need to start
NOT_ON_VERCEL = {".venv", "models", "data", ".env", ".git", ".pytest_cache", "convert-venv", "docs", "tests"}
# Settings of this computer that must not leak into the "Vercel" run
SETTINGS = ("DATA_DIR", "BASE_URL", "PORT", "DEMO_MODE", "SESSION_SECRET", "ATTACHMENT_MAX_MB", "SEED_DEMO_DATA",
            "TURSO_DATABASE_URL", "TURSO_AUTH_TOKEN")


def vercel(temp: Path, **settings) -> dict:
    """The environment of a Vercel function. An empty value counts as "not set" and also keeps
    the .env file of this computer from filling the setting in."""
    env = {**os.environ, **{name: "" for name in SETTINGS}}
    env.update(VERCEL="1", VERCEL_PROJECT_PRODUCTION_URL="helping-desk-test.vercel.app",
               TMPDIR=str(temp), PYTHONDONTWRITEBYTECODE="1")
    env.update(settings)
    return env


def set_read_only(folder: Path, read_only: bool) -> None:
    for path in [folder, *folder.rglob("*")]:
        mode = path.stat().st_mode
        path.chmod(mode & ~0o222 if read_only else mode | 0o200)


def copy_for_vercel(tmp_path: Path) -> tuple[Path, Path]:
    """The project as Vercel gets it from GitHub, and an empty temporary folder."""
    project, temp = tmp_path / "project", tmp_path / "tmp"
    shutil.copytree(ROOT, project, ignore=lambda folder, names: (
        NOT_ON_VERCEL & set(names) if Path(folder) == ROOT else {"__pycache__"} & set(names)))
    (project / "data").mkdir()                   # a clone from GitHub has an empty data/ folder
    temp.mkdir()
    return project, temp


def test_d16_on_vercel_the_data_goes_to_the_temporary_folder(tmp_path):
    show = ("from app import config; print(config.DATA_DIR, config.BASE_URL, config.DEMO_MODE, "
            "config.SEED_DEMO_DATA, config.ATTACHMENT_MAX_MB, sep='|')")

    def settings(**changes) -> list[str]:
        started = subprocess.run([sys.executable, "-c", show], cwd=ROOT, env=vercel(tmp_path, **changes),
                                 capture_output=True, text=True, check=True)
        return started.stdout.strip().split("|")

    data_dir, base_url, demo_mode, seed, file_mb = settings()
    assert Path(data_dir).resolve() == (tmp_path / "helping-desk").resolve()
    assert base_url == "https://helping-desk-test.vercel.app"
    assert demo_mode == "False"                  # D-07: no demo passwords on a public address by itself
    assert (seed, file_mb) == ("True", "4")      # Vercel takes requests of at most 4.5 MB
    assert settings(DEMO_MODE="true")[2] == "True"
    # Vercel did not tell the address: the site is still not "this computer"
    assert settings(VERCEL_PROJECT_PRODUCTION_URL="", VERCEL_URL="")[2] == "False"
    # on this computer nothing changes
    assert settings(VERCEL="") == [str(ROOT / "data"), "http://localhost:3000", "True", "False", "5"]


def test_d16_the_site_starts_from_a_read_only_folder_and_adds_the_demo_data(tmp_path):
    """Before the fix every /api request on Vercel answered 500 FUNCTION_INVOCATION_FAILED: the
    server wrote its session key and its database into the read-only data/ folder."""
    project, temp = copy_for_vercel(tmp_path)
    check = textwrap.dedent("""
        from contextlib import closing
        from fastapi.testclient import TestClient
        from app import config, db
        from app.main import app

        name, email, password = config.DEMO_STUDENTS[2]
        with TestClient(app, base_url=config.BASE_URL) as client:
            articles = client.get("/api/faq").json()["articles"]
            file_mb = client.get("/api/config").json()["fileLimitMb"]
            signed_in = client.post("/api/student/login", json={"email": email, "password": password})
            sent = client.post("/api/requests", json={"subject": "Portal login", "problem":
                               "I can't log in to the student portal, the password reset link does not work"})
        with closing(db.connect()) as conn:
            requests = conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0]
        print(len(articles), file_mb, signed_in.status_code, sent.status_code, requests,
              config.DB_PATH.exists(), sep="|")
    """)
    show = "from app import config; print(config.DATA_DIR, config.DEMO_MODE, config.SEED_DEMO_DATA, sep='|')"
    set_read_only(project, True)
    try:
        started = subprocess.run([sys.executable, "-c", check], cwd=project, capture_output=True, text=True,
                                 env=vercel(temp, DEMO_MODE="true", AUTOMATIONS_IN_BACKGROUND="false"),
                                 timeout=600)
        # Vercel shows VERCEL=1 only when "system environment variables" are on: a read-only
        # project folder alone is enough to keep the data in the temporary folder
        unmarked = subprocess.run([sys.executable, "-c", show], cwd=project, capture_output=True, text=True,
                                  env=vercel(temp, VERCEL="", VERCEL_PROJECT_PRODUCTION_URL=""), timeout=120)
    finally:
        set_read_only(project, False)            # so that pytest can remove the copy
    assert started.returncode == 0, started.stderr[-3000:]
    assert unmarked.returncode == 0, unmarked.stderr[-3000:]
    data_dir, demo_mode, seed = unmarked.stdout.strip().split("|")
    assert Path(data_dir).resolve() == (temp / "helping-desk").resolve()
    assert (demo_mode, seed) == ("False", "True")    # BASE_URL is localhost here, yet no demo by itself
    articles, file_mb, signed_in, sent, requests, database = started.stdout.strip().splitlines()[-1].split("|")
    assert int(articles) == 36                   # the example FAQ answers, 12 in each language
    assert file_mb == "4"
    assert (signed_in, sent) == ("200", "200")   # a demo student signs in and sends a request
    assert int(requests) > 200                   # the demo requests and the new one
    assert database == "True"
    assert not any((project / "data").iterdir())  # nothing was written into the project


def test_d17_the_server_starts_without_the_public_folder(tmp_path):
    """After the D-16 fix every /api request on Vercel still answered 500 FUNCTION_INVOCATION_FAILED.
    Vercel sends the files of public/ from its own CDN and does not put the folder next to the
    server, and the server stopped at start because it could not find public/ to serve it."""
    project, temp = copy_for_vercel(tmp_path)
    shutil.rmtree(project / "public")
    check = textwrap.dedent("""
        from fastapi.testclient import TestClient
        from app import config
        from app.main import app

        with TestClient(app, base_url=config.BASE_URL) as client:
            print(*(client.get(path).status_code for path in ("/api/config", "/api/faq", "/favicon.ico", "/")),
                  sep="|")
    """)
    set_read_only(project, True)
    try:
        started = subprocess.run([sys.executable, "-c", check], cwd=project, capture_output=True, text=True,
                                 env=vercel(temp, AUTOMATIONS_IN_BACKGROUND="false"), timeout=300)
    finally:
        set_read_only(project, False)
    assert started.returncode == 0, started.stderr[-3000:]
    # the server answers; the pages and the icon come from Vercel itself, not from this server
    assert started.stdout.strip().splitlines()[-1] == "200|200|404|404"
