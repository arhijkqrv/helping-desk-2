"""Files in a conversation: a screenshot or a document (PNG, JPG or PDF, up to 5 MB).

A file is a message of the conversation that carries the file (app/services.py, attach_file),
so it counts like any answer: a file from the student ends the waiting, the other side gets
an email, the student sees "New answer".

The files live in data/attachments under random names, outside public/, so no address opens
them on its own. Only two routes give them out, and only after the usual checks: the student
who owns the request, signed in (app/routes_public.py), and the staff who can see the request
(app/routes_staff.py).
"""

import secrets
import sqlite3
import unicodedata
from pathlib import Path
from urllib.parse import unquote

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse

from app import config

# What a file really is comes from its first bytes, not from its name or the browser's word.
KINDS = [
    (b"\x89PNG\r\n\x1a\n", "image/png", ".png"),
    (b"\xff\xd8\xff", "image/jpeg", ".jpg"),
    (b"%PDF-", "application/pdf", ".pdf"),
]
NAME_MAX = 80                    # characters of a file name, without the extension
FORBIDDEN_IN_NAMES = set('<>:"/\\|?*')


def folder() -> Path:
    return config.DATA_DIR / "attachments"


def too_big() -> HTTPException:
    return HTTPException(status_code=413, detail=f"The file is larger than {config.ATTACHMENT_MAX_MB} MB.")


async def read_upload(request: Request) -> tuple[str, bytes]:
    """FastAPI dependency: the uploaded file as (name, bytes).

    The page sends the file itself as the body and its name in the X-File-Name header, written
    with encodeURIComponent (a header holds only Latin letters). Another site can not send that
    header without the browser asking this server first, which it never allows. A body over the
    limit is refused before it is read to the end."""
    name = request.headers.get("x-file-name")
    if name is None:
        raise HTTPException(status_code=400, detail="Choose a file to attach.")
    limit = config.ATTACHMENT_MAX_MB * 1024 * 1024
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > limit:
        raise too_big()
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > limit:
            raise too_big()
    if not data:
        raise HTTPException(status_code=400, detail="The file is empty.")
    return unquote(name), bytes(data)


def kind_of(data: bytes) -> tuple[str, str]:
    """(content type, extension) of an allowed file; ValueError for anything else."""
    for start, content_type, extension in KINDS:
        if data.startswith(start):
            return content_type, extension
    raise ValueError("Only PNG, JPG and PDF files can be attached.")


def clean_name(name: str, extension: str) -> str:
    """The name people see: no folders, no signs that break a download, the real extension.
    'C:\\Users\\me\\Скриншот 1.PNG' -> 'Скриншот 1.png'."""
    name = unicodedata.normalize("NFC", name).replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(sign for sign in name if sign.isprintable() and sign not in FORBIDDEN_IN_NAMES)
    stem = name.rsplit(".", 1)[0] if "." in name else name
    return (stem.strip(" .")[:NAME_MAX].strip(" .") or "file") + extension


def save(data: bytes, extension: str) -> str:
    """Writes the file under a random name and returns that name (kept in the database)."""
    folder().mkdir(parents=True, exist_ok=True)
    stored = secrets.token_hex(16) + extension
    (folder() / stored).write_bytes(data)
    return stored


def remove(stored: str | None) -> None:
    if stored:
        (folder() / stored).unlink(missing_ok=True)


def download(conn: sqlite3.Connection, request_id: int, message_id: int, *, for_student: bool) -> FileResponse:
    """The file of a message of this request. The caller has already checked who may see the
    request; a student never gets the file of an internal note."""
    message = conn.execute(
        "SELECT * FROM messages WHERE id = ? AND request_id = ? AND file_stored IS NOT NULL",
        (message_id, request_id)).fetchone()
    if message is None or (for_student and message["internal"]) or not (folder() / message["file_stored"]).is_file():
        raise HTTPException(status_code=404, detail="File not found.")
    # inline: a picture or a PDF opens in a new tab of the browser
    return FileResponse(folder() / message["file_stored"], media_type=message["file_type"],
                        filename=message["file_name"], content_disposition_type="inline")
