"""Passwords and request limits. Who is signed in is decided in app/accounts.py."""

import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from app import config

PBKDF2_ITERATIONS = 600_000


# ------------------------------------------------------------------- passwords
def hash_password(password: str) -> str:
    """Salted PBKDF2-SHA256 hash, stored as 'pbkdf2_sha256$iterations$salt$hash'."""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt, expected = stored.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                     bytes.fromhex(salt), int(iterations))
    except (ValueError, AttributeError):
        return False
    return hmac.compare_digest(digest.hex(), expected)


# A hash of a random password: used to spend the same time on unknown logins.
DUMMY_HASH = hash_password(secrets.token_hex(16))


def temporary_password() -> str:
    """A random password for a new account or after a reset. Its owner has to replace it."""
    return secrets.token_urlsafe(9)          # 12 characters


def new_session_key() -> str:
    """Stored with the account and inside the sign-in cookie. A new key (after a password
    change) makes every older sign-in of that account invalid."""
    return secrets.token_hex(16)


# ----------------------------------------------------------------- rate limits
class RateLimiter:
    """Allows at most N requests per time window for every client address."""

    def __init__(self) -> None:
        self._hits: dict[tuple[str, str], deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, bucket: str, key: str, *, count: bool = True) -> None:
        """Refuse the request when the limit is reached; otherwise count it.
        With count=False the request is only checked (see wrong_password below)."""
        if not config.RATE_LIMIT_ENABLED:
            return
        limit, window = config.RATE_LIMITS[bucket]
        now = time.monotonic()
        with self._lock:
            if len(self._hits) > 10_000:      # keep memory bounded
                self._hits.clear()
            hits = self._hits[(bucket, key)]
            while hits and now - hits[0] > window:
                hits.popleft()
            if len(hits) >= limit:
                raise HTTPException(status_code=429,
                                    detail="Too many requests. Please wait a minute and try again.")
            if count:
                hits.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()


def client_address(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def rate_limit(bucket: str):
    """FastAPI dependency: `dependencies=[Depends(rate_limit("submit"))]`."""
    def dependency(request: Request) -> None:
        limiter.check(bucket, client_address(request))
    return dependency


# Guessing passwords: only wrong passwords are counted, so signing in and out many times
# (as in a demo, or several colleagues behind one address) never locks anybody out.
def too_many_wrong_passwords(request: Request) -> None:
    """Dependency of the sign-in endpoints: refuse when this address has guessed too often."""
    limiter.check("login", client_address(request), count=False)


def wrong_password(request: Request) -> None:
    """Count one wrong password for this address."""
    limiter.check("login", client_address(request))


# Guessing tracking codes: only the codes that did not open a request are counted. An open
# request page asks for news every few seconds, also from many students behind one address
# (the Wi-Fi of the university), and is never stopped.
def too_many_wrong_codes(request: Request) -> None:
    """Dependency of the tracking page: refuse when this address has guessed too often."""
    limiter.check("track", client_address(request), count=False)


def wrong_code(request: Request) -> None:
    """Count one code that did not open a request for this address."""
    limiter.check("track", client_address(request))
