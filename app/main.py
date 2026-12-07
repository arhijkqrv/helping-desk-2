"""The web application: FastAPI server, security middleware and static pages.

Start it with `python run.py` and open http://localhost:3000
"""

import asyncio
import logging
import mimetypes
import re
import threading
from contextlib import asynccontextmanager, closing
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app import config, db, i18n, routes_accounts, routes_check, routes_public, routes_staff, routing, services
from app.ai import classifier, quality

log = logging.getLogger("helpdesk")
AUTOMATION_CHECK_SECONDS = 60

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
    "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)


async def automation_loop() -> None:
    """Workflow automation: once a minute the system escalates overdue requests, reminds
    silent students, closes unanswered requests and removes old personal data."""
    while True:
        try:
            done = await asyncio.to_thread(services.run_automations)
            if any(done.values()):
                log.info("Automations: %s", done)
        except Exception:
            log.exception("Automation run failed")
        await asyncio.sleep(AUTOMATION_CHECK_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    with closing(db.connect()) as conn:
        routing.load(conn)       # routing rules set by an admin
    classifier.load()            # trains the model on the first start if needed
    quality.load()               # the letter pairs of the "real words?" check
    task = asyncio.create_task(automation_loop()) if config.AUTOMATIONS_IN_BACKGROUND else None
    yield
    if task:
        task.cancel()


# The API description is served below, only in demo mode.
app = FastAPI(title="Helping Desk", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

app.add_middleware(
    SessionMiddleware,
    secret_key=config.session_secret(),
    session_cookie="helpdesk_session",
    max_age=8 * 60 * 60,         # staff stay signed in for a working day
    same_site="lax",
    https_only=config.BASE_URL.startswith("https://"),
)


_demo_data_lock = threading.Lock()
_demo_data_checked = False


def add_demo_data_once() -> None:
    """On Vercel the database is new after every restart (defect D-16): the first request fills
    it with the demo data, which takes some seconds; requests that come meanwhile wait for it."""
    global _demo_data_checked
    with _demo_data_lock:
        if _demo_data_checked:
            return
        try:
            from scripts import seed_demo
            if seed_demo.seed_if_empty():
                log.info("Demo data added to the new database")
        except Exception:
            log.exception("Demo data could not be added")
        _demo_data_checked = True


@app.middleware("http")
async def demo_data_first(request: Request, call_next):
    if config.SEED_DEMO_DATA and config.DEMO_MODE and not _demo_data_checked:
        await asyncio.to_thread(add_demo_data_once)
    return await call_next(request)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    if not request.url.path.startswith("/api/docs"):   # the API docs page loads its own scripts
        response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
    if config.BASE_URL.startswith("https://"):
        # a site published with HTTPS: browsers never go back to plain HTTP for it
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    else:
        # pages, scripts and styles: the browser always asks whether the file has changed,
        # so nobody keeps working with an old version of the site after an update
        response.headers["Cache-Control"] = "no-cache"
    return response


# Every answer bigger than 1 KB travels compressed: a page is about 3.6 times lighter.
app.add_middleware(GZipMiddleware, minimum_size=1024)


# Every error is returned as {"error": "..."} so the pages can show it, in the language of the page.
@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    message = i18n.translate(exc.detail, i18n.language_of(request)) if isinstance(exc.detail, str) else exc.detail
    return JSONResponse({"error": message}, status_code=exc.status_code)


# How fields are called on the forms, for "Please fill in: Subject."
FIELD_LABELS = {"subject": "Subject", "problem": "Description", "details": "Additional details",
                "name": "Name", "email": "Email", "password": "Password", "body": "Message"}


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    """The first problem as one readable sentence, plus the name of the field it is about,
    so that the page can point at that field."""
    first = exc.errors()[0] if exc.errors() else {}
    kind, message = first.get("type", ""), str(first.get("msg", "Invalid data."))
    location = first.get("loc") or ()
    field = location[-1] if len(location) > 1 and isinstance(location[-1], str) else None
    language = i18n.language_of(request)
    if kind == "missing":
        message = (i18n.tr(language, "Please fill in: {field}.", field=FIELD_LABELS[field]) if field in FIELD_LABELS
                   else i18n.tr(language, "Please fill in all fields."))
    elif kind == "value_error":
        message = i18n.translate(message.removeprefix("Value error, "), language)
    else:
        message = i18n.tr(language, "The request could not be read. Please check the form and try again.")
        field = None
    return JSONResponse({"error": message, "field": field}, status_code=400)


app.include_router(routes_public.router)
app.include_router(routes_accounts.router)
app.include_router(routes_staff.router)
app.include_router(routes_check.router)


# The description of the API helps the team and the defense; a published site does not show
# how it is built, so outside demo mode both addresses answer "Not found".
@app.get("/api/openapi.json", include_in_schema=False)
def openapi_schema() -> JSONResponse:
    if not config.DEMO_MODE:
        raise StarletteHTTPException(status_code=404, detail="Not found.")
    return JSONResponse(app.openapi())


@app.get("/api/docs", include_in_schema=False)
def api_docs() -> HTMLResponse:
    if not config.DEMO_MODE:
        raise StarletteHTTPException(status_code=404, detail="Not found.")
    return get_swagger_ui_html(openapi_url="/api/openapi.json", title="Helping Desk API")


@app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
               include_in_schema=False)
def unknown_api(path: str, request: Request) -> JSONResponse:
    return JSONResponse({"error": i18n.tr(i18n.language_of(request), "Not found.")}, status_code=404)


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    """Browsers ask for /favicon.ico by themselves: the lightbulb of the top bar. On Vercel the
    public/ folder is not next to the server (defect D-17)."""
    icon = config.PUBLIC_DIR / "favicon.svg"
    if not icon.is_file():
        return Response(status_code=404)
    return FileResponse(icon, media_type="image/svg+xml")


# On Windows the type of a file is looked up in the registry, where ".js" is sometimes
# registered as plain text. Browsers then refuse to run the scripts, so set the types here.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")

# A page needs only the dictionary of its own language: the two dictionaries together were
# two thirds of every page. The language comes from ?lang= in the address, else from the "lang"
# cookie that public/common.js keeps. Without either (the very first visit) the page keeps
# both dictionaries, as written in the file, and the script picks one.
DICTIONARY_SCRIPT = re.compile(r'\n[ \t]*<script src="/lang/(ru|kk)\.js" defer></script>')
CONDITIONAL_HEADERS = {b"if-none-match", b"if-modified-since"}


def page_language(request: Request) -> str | None:
    for value in (request.query_params.get("lang"), request.cookies.get("lang")):
        if value in config.LANGUAGES:
            return value
    return None


class Pages(StaticFiles):
    """The files of public/. An HTML page is sent with the dictionary of its language only and
    with the right <html lang>, so it is never answered with "not modified" from the cache:
    the same file looks different in another language."""

    async def get_response(self, path: str, scope) -> HTMLResponse | FileResponse:
        if path == "." or path.endswith(".html") or "." not in path.rsplit("/", 1)[-1]:
            scope = {**scope, "headers": [(key, value) for key, value in scope["headers"]
                                          if key not in CONDITIONAL_HEADERS]}
        response = await super().get_response(path, scope)
        if not isinstance(response, FileResponse) or not str(response.path).endswith(".html"):
            return response
        html = Path(response.path).read_text(encoding="utf-8")
        language = page_language(Request(scope))
        if language:
            html = DICTIONARY_SCRIPT.sub(lambda tag: tag.group(0) if tag.group(1) == language else "", html)
            html = html.replace('<html lang="en">', f'<html lang="{language}">', 1)
        return HTMLResponse(html, status_code=response.status_code, headers={"Vary": "Cookie"})


# Everything else is a static page from the public/ folder. Vercel sends these files from its own
# CDN and does not put the folder next to the server (defect D-17): there is nothing to serve here.
if config.PUBLIC_DIR.is_dir():
    app.mount("/", Pages(directory=config.PUBLIC_DIR, html=True), name="public")
