"""Turso (turso.tech): the database of the site on Vercel, where a file on the disk does not last.

Turso keeps an SQLite-compatible database in the cloud and runs the SQL it gets over HTTPS
(the "pipeline" API: https://docs.turso.tech/sdk/http/reference). This module gives the rest of
the site the same connection that Python's sqlite3 module gives: execute, fetchone, fetchall,
lastrowid, commit, rollback. So every query of the site stays as it is.

It is used when TURSO_DATABASE_URL and TURSO_AUTH_TOKEN are set (app/config.py); without them
the site keeps its database in a file, as before (app/db.py).

How the sqlite3 module behaves, and so how this connection behaves:
- INSERT, UPDATE, DELETE and REPLACE start a transaction by themselves; commit() ends it and
  close() without commit() throws it away. A transaction is one "stream" of Turso (one
  connection on its side); the stream goes from request to request with its "baton".
- Every other statement outside a transaction runs on its own and is saved at once.
- Foreign keys are switched on for every stream, as app/db.py does for a file.
Turso gives a transaction about 5 seconds, so the site keeps its transactions short.
"""

import base64
import logging
import sqlite3
import threading
import time

import httpx

log = logging.getLogger("helpdesk.turso")

TIMEOUT = 30                  # seconds for one HTTP request
WRITES = {"INSERT", "UPDATE", "DELETE", "REPLACE"}   # what starts a transaction, as in sqlite3
STATEMENTS_PER_REQUEST = 200  # a long list of statements goes in several HTTP requests
BUSY_RETRIES = 5              # another transaction is writing: try the first write again

_client: httpx.Client | None = None
_client_lock = threading.Lock()


def client() -> httpx.Client:
    """One HTTP client for the whole server: it keeps the connection to Turso open."""
    global _client
    with _client_lock:
        if _client is None:
            _client = httpx.Client(timeout=TIMEOUT)
        return _client


def http_address(url: str) -> str:
    """Turso shows the address as libsql://name-org.turso.io; over HTTP it is https://..."""
    url = url.strip().rstrip("/")
    for scheme in ("libsql://", "wss://", "ws://"):
        if url.startswith(scheme):
            return "https://" + url[len(scheme):]
    return url


# ------------------------------------------------------------------ values
def encode(value) -> dict:
    """A Python value as Turso expects it in a statement."""
    if value is None:
        return {"type": "null"}
    if isinstance(value, bool):
        return {"type": "integer", "value": str(int(value))}
    if isinstance(value, int):
        return {"type": "integer", "value": str(value)}
    if isinstance(value, float):
        return {"type": "float", "value": value}
    if isinstance(value, str):
        return {"type": "text", "value": value}
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"type": "blob", "base64": base64.b64encode(bytes(value)).decode("ascii").rstrip("=")}
    raise sqlite3.ProgrammingError(f"Error binding parameter: type '{type(value).__name__}' is not supported")


def decode(cell: dict):
    """A value of a result row as Python's sqlite3 gives it."""
    kind = cell.get("type")
    if kind == "null":
        return None
    if kind == "integer":
        return int(cell["value"])
    if kind == "float":
        return float(cell["value"])
    if kind == "text":
        return cell["value"]
    if kind == "blob":
        text = cell.get("base64") or ""
        return base64.b64decode(text + "=" * (-len(text) % 4))
    raise sqlite3.InterfaceError(f"Turso sent a value of an unknown type: {kind}")


def statement(sql: str, parameters=()) -> dict:
    stmt = {"sql": sql}
    if isinstance(parameters, dict):
        stmt["named_args"] = [{"name": name if name[:1] in ":@$" else ":" + name, "value": encode(value)}
                              for name, value in parameters.items()]
    else:
        stmt["args"] = [encode(value) for value in parameters]
    return {"type": "execute", "stmt": stmt}


def first_word(sql: str) -> str:
    """The keyword a statement starts with, after spaces and comments."""
    text = sql.lstrip()
    while text.startswith(("--", "/*")):
        if text.startswith("--"):
            end = text.find("\n")
            text = "" if end < 0 else text[end + 1:].lstrip()
        else:
            end = text.find("*/")
            text = "" if end < 0 else text[end + 2:].lstrip()
    word = ""
    for char in text:
        if not char.isalpha():
            break
        word += char
    return word.upper()


def split_script(script: str) -> list[str]:
    """The statements of a script, the way SQLite itself reads them (comments and strings may
    hold a semicolon)."""
    statements, current = [], ""
    for line in script.splitlines(keepends=True):
        current += line
        if sqlite3.complete_statement(current):
            statements.append(current.strip())
            current = ""
    if first_word(current):
        statements.append(current.strip())
    return [text for text in statements if first_word(text)]


# ------------------------------------------------------------------ results
class Row:
    """What sqlite3.Row gives: row["name"] (in any case), row[0], unpacking and keys()."""

    __slots__ = ("_names", "_values", "_index")

    def __init__(self, names: tuple[str, ...], values: tuple, index: dict[str, int]):
        self._names, self._values, self._index = names, values, index

    def __getitem__(self, key):
        if isinstance(key, (int, slice)):
            return self._values[key]
        position = self._index.get(str(key).lower())
        if position is None:
            raise IndexError("No item with that key")
        return self._values[position]

    def keys(self) -> list[str]:
        return list(self._names)

    def __iter__(self):
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)

    def __eq__(self, other) -> bool:
        if isinstance(other, Row):
            return self._names == other._names and self._values == other._values
        return NotImplemented

    def __hash__(self) -> int:
        return hash((self._names, self._values))

    def __repr__(self) -> str:
        return f"<Row {dict(zip(self._names, self._values))}>"


class Cursor:
    """The answer to one statement: the rows, the new id and how many rows changed."""

    def __init__(self, result: dict | None = None):
        result = result or {}
        names = tuple(column.get("name") or "" for column in result.get("cols") or [])
        index: dict[str, int] = {}
        for position, name in enumerate(names):
            index.setdefault(name.lower(), position)
        self._rows = [Row(names, tuple(decode(cell) for cell in row), index) for row in result.get("rows") or []]
        self._position = 0
        self.description = tuple((name, None, None, None, None, None, None) for name in names) or None
        rowid = result.get("last_insert_rowid")
        self.lastrowid = int(rowid) if rowid is not None else None
        # sqlite3 gives -1 for a SELECT and the number of changed rows otherwise
        self.rowcount = -1 if names else int(result.get("affected_row_count") or 0)

    def fetchone(self):
        if self._position >= len(self._rows):
            return None
        self._position += 1
        return self._rows[self._position - 1]

    def fetchmany(self, size: int = 1) -> list:
        rows = self._rows[self._position:self._position + size]
        self._position += len(rows)
        return rows

    def fetchall(self) -> list:
        rows = self._rows[self._position:]
        self._position = len(self._rows)
        return rows

    def __iter__(self):
        while (row := self.fetchone()) is not None:
            yield row

    def close(self) -> None:
        self._rows = []


def error_of(result: dict) -> sqlite3.Error:
    """An error of Turso as the sqlite3 module would raise it."""
    error = result.get("error") or {}
    message = error.get("message") or "Turso could not run the statement"
    code = error.get("code") or ""
    kind = sqlite3.IntegrityError if "CONSTRAINT" in code or "constraint failed" in message.lower() \
        else sqlite3.OperationalError
    problem = kind(message)
    problem.sqlite_errorname = code
    return problem


def busy(problem: sqlite3.Error) -> bool:
    name = getattr(problem, "sqlite_errorname", "") or ""
    return "BUSY" in name or "LOCKED" in name or "database is locked" in str(problem)


# --------------------------------------------------------------- connection
class Connection:
    """A connection to the Turso database with the methods of sqlite3.Connection the site uses."""

    def __init__(self, url: str, token: str):
        self.url = http_address(url)
        self.token = token
        self.row_factory = None          # set by habit (sqlite3.Row): the rows are always Row here
        self.in_transaction = False
        self._baton: str | None = None
        self._base_url: str | None = None

    # ---- the HTTP part
    def _pipeline(self, requests: list[dict], *, keep: bool) -> list[dict]:
        """Send the requests in one HTTP request; keep=True keeps the stream (the transaction)
        open for the next one. Returns the results of the requests (without the closing one)."""
        body = {"baton": self._baton, "requests": requests if keep else requests + [{"type": "close"}]}
        address = (self._base_url or self.url) + "/v2/pipeline"
        try:
            response = client().post(address, json=body, headers={"Authorization": f"Bearer {self.token}"})
        except httpx.HTTPError as problem:
            self._forget_stream()
            raise sqlite3.OperationalError(f"Turso can not be reached: {problem.__class__.__name__}") from None
        if response.status_code != 200:
            self._forget_stream()
            raise sqlite3.OperationalError(f"Turso answered HTTP {response.status_code}: {response.text[:200]}")
        answer = response.json()
        if keep and answer.get("baton"):
            self._baton = answer["baton"]
            self._base_url = answer.get("base_url") or self._base_url
        else:
            self._forget_stream()
        results = answer.get("results") or []
        if len(results) < len(requests):
            raise sqlite3.OperationalError("Turso did not answer every statement")
        return results[:len(requests)]

    def _forget_stream(self) -> None:
        self._baton, self._base_url = None, None
        self.in_transaction = False

    def _run(self, requests: list[dict], *, keep: bool, per_request: int = STATEMENTS_PER_REQUEST) -> list[dict]:
        """Like _pipeline, in parts of per_request statements; the first error is raised."""
        results = []
        for start in range(0, len(requests), per_request):
            part = requests[start:start + per_request]
            last = start + per_request >= len(requests)
            results += self._pipeline(part, keep=keep or not last)
        for result in results:
            if result.get("type") == "error":
                raise error_of(result)
        return [result.get("response", {}).get("result") or {} for result in results]

    def _when_free(self, work):
        """work() outside a transaction. When another transaction is writing at that moment
        (SQLITE_BUSY), nothing of this one has happened yet, so it is tried again a little later."""
        for attempt in range(BUSY_RETRIES + 1):
            try:
                return work()
            except sqlite3.OperationalError as problem:
                if not busy(problem) or attempt == BUSY_RETRIES:
                    raise
                self.close()
                time.sleep(0.2 * (attempt + 1))
        raise AssertionError("unreachable")

    def _begin_with(self, requests: list[dict]) -> list[dict]:
        """A write outside a transaction: a new stream with foreign keys on, BEGIN, then the
        statements, as the sqlite3 module does."""
        opening = [statement("PRAGMA foreign_keys = ON"), statement("BEGIN")]
        results = self._pipeline(opening + requests[:STATEMENTS_PER_REQUEST], keep=True)
        if results[1].get("type") == "ok":
            self.in_transaction = True
        for result in results:
            if result.get("type") == "error":
                raise error_of(result)
        rest = self._run(requests[STATEMENTS_PER_REQUEST:], keep=True) if len(requests) > STATEMENTS_PER_REQUEST else []
        return [result.get("response", {}).get("result") or {} for result in results[2:]] + rest

    def _execute_all(self, sql: str, requests: list[dict]) -> list[dict]:
        if self.in_transaction:
            return self._run(requests, keep=True)
        if first_word(sql) in WRITES:
            return self._when_free(lambda: self._begin_with(requests))
        return self._when_free(lambda: self._run(requests, keep=False))

    # ---- what the site calls
    def execute(self, sql: str, parameters=()) -> Cursor:
        return Cursor(self._execute_all(sql, [statement(sql, parameters)])[0])

    def executemany(self, sql: str, seq_of_parameters) -> Cursor:
        requests = [statement(sql, parameters) for parameters in seq_of_parameters]
        cursor = Cursor()
        if requests:
            results = self._execute_all(sql, requests)
            cursor.rowcount = sum(int(result.get("affected_row_count") or 0) for result in results)
        return cursor

    def executescript(self, script: str) -> Cursor:
        """As in sqlite3: first commit, then run the statements one after another."""
        self.commit()
        statements = [statement(text) for text in split_script(script)]
        if statements:
            self._when_free(lambda: self._run(statements, keep=False))
        return Cursor()

    def commit(self) -> None:
        if self.in_transaction:
            try:
                self._run([statement("COMMIT")], keep=False)
            finally:
                self._forget_stream()

    def rollback(self) -> None:
        if self.in_transaction:
            try:
                self._run([statement("ROLLBACK")], keep=False)
            finally:
                self._forget_stream()

    def close(self) -> None:
        """Closing the stream throws away a transaction that was not committed."""
        if self._baton is not None:
            try:
                self._pipeline([], keep=False)
            except sqlite3.Error:
                pass
        self._forget_stream()

    def cursor(self) -> "Connection":
        return self

    def __enter__(self) -> "Connection":
        return self

    def __exit__(self, kind, value, traceback) -> None:
        """`with conn:` commits, or rolls back after an error, as in sqlite3."""
        if kind is None:
            self.commit()
        else:
            self.rollback()


# ------------------------------------------------------- the whole database
# Tables of SQLite or of Turso itself, never copied.
OWN_TABLES = "name NOT LIKE 'sqlite\\_%' ESCAPE '\\' AND name NOT LIKE 'libsql\\_%' ESCAPE '\\' " \
             "AND name NOT LIKE '\\_%' ESCAPE '\\'"
APPLY_PER_REQUEST = 1000      # changes per HTTP request when a working copy is sent back


def tables(conn) -> list[str]:
    """The tables of the site in the order they were created."""
    return [row[0] for row in conn.execute(
        f"SELECT name FROM sqlite_master WHERE type = 'table' AND {OWN_TABLES} ORDER BY rowid")]


def columns_of(conn, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')]


def snapshot(conn, skip=()) -> dict[str, dict[int, tuple]]:
    """Every row of every table, by its rowid."""
    return {table: {row[0]: tuple(row[1:]) for row in conn.execute(f'SELECT rowid, * FROM "{table}"')}
            for table in tables(conn) if table not in skip}


def copy_into(source, target: sqlite3.Connection, skip=()) -> None:
    """Make the empty SQLite database `target` a copy of `source`: tables, indexes, rows (not of
    the tables in `skip`) and the counters of AUTOINCREMENT, so that a new row gets the id it
    would get in `source`."""
    definitions = source.execute(
        f"SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND {OWN_TABLES} "
        "ORDER BY CASE type WHEN 'table' THEN 0 ELSE 1 END, rowid").fetchall()
    for (sql,) in definitions:
        target.execute(sql)
    for table in tables(source):
        if table in skip:
            continue
        columns = columns_of(source, table)
        rows = source.execute(f'SELECT rowid, * FROM "{table}"').fetchall()
        if rows:
            names = ", ".join(["rowid"] + [f'"{column}"' for column in columns])
            marks = ", ".join("?" * (len(columns) + 1))
            target.executemany(f'INSERT INTO "{table}" ({names}) VALUES ({marks})', [tuple(row) for row in rows])
    if source.execute("SELECT 1 FROM sqlite_master WHERE name = 'sqlite_sequence'").fetchone():
        counters = source.execute("SELECT name, seq FROM sqlite_sequence").fetchall()
        target.execute("DELETE FROM sqlite_sequence")
        target.executemany("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", [tuple(row) for row in counters])
    target.commit()


def changes(before: dict[str, dict[int, tuple]], after_conn: sqlite3.Connection, skip=()) -> list[dict]:
    """The statements that turn a database that looked like `before` into `after_conn`:
    removed rows, changed rows and new rows, each found by its rowid."""
    after = snapshot(after_conn, skip)
    deletes, updates, inserts = [], [], []
    for table, rows in after.items():
        columns = columns_of(after_conn, table)
        old = before.get(table, {})
        for rowid in sorted(old.keys() - rows.keys()):
            deletes.append(statement(f'DELETE FROM "{table}" WHERE rowid = ?', (rowid,)))
        names = ", ".join(["rowid"] + [f'"{column}"' for column in columns])
        marks = ", ".join("?" * (len(columns) + 1))
        sets = ", ".join(f'"{column}" = ?' for column in columns)
        for rowid, values in rows.items():
            if rowid not in old:
                inserts.append(statement(f'INSERT INTO "{table}" ({names}) VALUES ({marks})', (rowid, *values)))
            elif old[rowid] != values:
                updates.append(statement(f'UPDATE "{table}" SET {sets} WHERE rowid = ?', (*values, rowid)))
    return deletes + updates + inserts


def apply(conn: Connection, statements: list[dict]) -> None:
    """Make the changes in one transaction, in as few HTTP requests as possible. Foreign keys
    are off meanwhile: the rows come from a database that has already checked them, and they
    arrive table by table, not parent before child."""
    if not statements:
        return
    conn.close()
    opened = conn._pipeline([statement("PRAGMA foreign_keys = OFF"), statement("BEGIN")], keep=True)
    for result in opened:
        if result.get("type") == "error":
            conn.close()
            raise error_of(result)
    conn.in_transaction = True
    try:
        conn._run(statements, keep=True, per_request=APPLY_PER_REQUEST)
        conn.commit()
    except Exception:
        conn.close()
        raise


def shared_secret(url: str, token: str, name: str, new_value: str) -> str:
    """A secret every copy of the server must share, such as the key of the sign-in cookies:
    kept in the database and made once, by whichever copy comes first."""
    conn = Connection(url, token)
    try:
        conn.executescript("CREATE TABLE IF NOT EXISTS secrets (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("INSERT OR IGNORE INTO secrets (name, value) VALUES (?, ?)", (name, new_value))
        conn.commit()
        return conn.execute("SELECT value FROM secrets WHERE name = ?", (name,)).fetchone()[0]
    finally:
        conn.close()
