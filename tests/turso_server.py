"""A stand-in for Turso in the tests: its HTTP pipeline API (docs.turso.tech/sdk/http/reference,
the HTTP v2 spec of libsql) in front of an SQLite file. As on Turso, every stream is one SQLite
connection, statements outside BEGIN are saved at once, a baton carries a stream from one HTTP
request to the next, and an error of one statement does not stop the others of a pipeline.

    server = TursoServer(path).start()      # server.url, server.token
    ...
    server.stop()

It also counts the HTTP requests and measures the longest transaction (Turso gives about 5 s)."""

import base64
import json
import secrets
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def to_python(value: dict):
    kind = value.get("type")
    if kind == "null":
        return None
    if kind == "integer":
        return int(value["value"])
    if kind == "float":
        return float(value["value"])
    if kind == "text":
        return value["value"]
    if kind == "blob":
        text = value["base64"]
        return base64.b64decode(text + "=" * (-len(text) % 4))
    raise ValueError(f"unknown value type {kind}")


def to_json(value) -> dict:
    if value is None:
        return {"type": "null"}
    if isinstance(value, int):
        return {"type": "integer", "value": str(value)}
    if isinstance(value, float):
        return {"type": "float", "value": value}
    if isinstance(value, str):
        return {"type": "text", "value": value}
    return {"type": "blob", "base64": base64.b64encode(bytes(value)).decode("ascii").rstrip("=")}


class Stream:
    def __init__(self, path, busy_timeout: float):
        self.conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=busy_timeout)
        self.began: float | None = None


class TursoServer:
    """delay = seconds every HTTP request takes, as over the internet; busy_timeout = how long a
    write waits for another transaction before it answers SQLITE_BUSY."""

    def __init__(self, path, token: str = "test-token", delay: float = 0.0, busy_timeout: float = 10.0):
        self.path, self.token, self.delay, self.busy_timeout = str(path), token, delay, busy_timeout
        self.streams: dict[str, Stream] = {}
        self.lock = threading.Lock()
        self.http_requests = 0
        self.longest_transaction = 0.0
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), self.handler())
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self) -> "TursoServer":
        self.thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        with self.lock:
            for stream in self.streams.values():
                stream.conn.close()
            self.streams.clear()

    # ------------------------------------------------------------- the work
    def execute(self, stream: Stream, stmt: dict) -> dict:
        sql = stmt["sql"]
        if "named_args" in stmt:
            args = {item["name"].lstrip(":@$"): to_python(item["value"]) for item in stmt["named_args"]}
        else:
            args = [to_python(value) for value in stmt.get("args", [])]
        word = sql.strip().split(None, 1)[0].upper() if sql.strip() else ""
        cursor = stream.conn.execute(sql, args)
        rows = cursor.fetchall()
        if word == "BEGIN":
            stream.began = time.monotonic()
        elif word in ("COMMIT", "ROLLBACK", "END"):
            self.transaction_ended(stream)
        return {
            "cols": [{"name": column[0], "decltype": None} for column in cursor.description or []],
            "rows": [[to_json(value) for value in row] for row in rows],
            "affected_row_count": max(cursor.rowcount, 0) if not cursor.description else 0,
            "last_insert_rowid": str(cursor.lastrowid) if cursor.lastrowid is not None else None,
        }

    def transaction_ended(self, stream: Stream) -> None:
        if stream.began is not None:
            self.longest_transaction = max(self.longest_transaction, time.monotonic() - stream.began)
            stream.began = None

    def pipeline(self, body: dict) -> tuple[int, dict]:
        baton = body.get("baton")
        with self.lock:
            stream = self.streams.pop(baton, None) if baton else Stream(self.path, self.busy_timeout)
        if stream is None:
            return 400, {"message": "the stream is not open any more"}
        results, closed = [], False
        for request in body.get("requests", []):
            kind = request.get("type")
            try:
                if kind == "execute":
                    results.append({"type": "ok", "response": {"type": "execute",
                                                               "result": self.execute(stream, request["stmt"])}})
                elif kind == "sequence":
                    stream.conn.executescript(request["sql"])
                    results.append({"type": "ok", "response": {"type": "sequence"}})
                elif kind == "close":
                    if stream.conn.in_transaction:
                        stream.conn.rollback()
                    self.transaction_ended(stream)
                    stream.conn.close()
                    closed = True
                    results.append({"type": "ok", "response": {"type": "close"}})
                else:
                    results.append({"type": "error", "error": {"message": f"unknown request {kind}"}})
            except sqlite3.Error as problem:
                results.append({"type": "error", "error": {
                    "message": str(problem), "code": getattr(problem, "sqlite_errorname", None) or "SQLITE_ERROR"}})
        new_baton = None
        if not closed:
            new_baton = secrets.token_hex(8)
            with self.lock:
                self.streams[new_baton] = stream
        return 200, {"baton": new_baton, "base_url": None, "results": results}

    # ------------------------------------------------------------- the HTTP part
    def handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:       # quiet
                pass

            def answer(self, status: int, data: dict) -> None:
                body = json.dumps(data).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                self.answer(200 if self.path == "/health" else 404, {})

            def do_POST(self) -> None:
                server.http_requests += 1
                if server.delay:
                    time.sleep(server.delay)
                if self.headers.get("Authorization") != f"Bearer {server.token}":
                    self.answer(401, {"message": "Unauthorized"})
                    return
                if self.path != "/v2/pipeline":
                    self.answer(404, {"message": "not found"})
                    return
                length = int(self.headers.get("Content-Length") or 0)
                status, data = server.pipeline(json.loads(self.rfile.read(length) or b"{}"))
                self.answer(status, data)

        return Handler
