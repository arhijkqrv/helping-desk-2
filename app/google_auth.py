"""Sign in with Google (optional).

A student or a staff member signs in with the university's Google account instead of a
password. It works only when GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are set in .env
(the README says how to get them); without them the button is not shown at all.

The way it goes (OpenID Connect, "authorization code flow"):
1. /api/auth/google/start sends the browser to Google with a random `state`, kept in the
   signed cookie of the site: it proves later that the answer belongs to this browser.
2. The person chooses an account at Google, and Google sends the browser back to
   /api/auth/google/callback with a one-time code.
3. The server exchanges the code for an ID token directly at Google, with the client secret
   and over HTTPS. Because the token comes straight from Google this way, it needs no
   extra signature check; who it is for, who made it and when it expires are still checked.
4. The token says who the person is: the email, whether Google verified it, the name and
   `hd`, the domain of the organisation's Google Workspace. Only verified addresses of the
   university (ALLOWED_EMAIL_DOMAINS) are let in.
5. A student with that email is signed in. A new student first checks the name and agrees to
   the processing of personal data, as in a normal registration. Staff accounts are made by
   the admin: Google only signs in an existing, active account.
"""

import base64
import json
import time
import urllib.request
from urllib.parse import urlencode

from app import config
from app.schemas import in_allowed_domain

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ISSUERS = {"https://accounts.google.com", "accounts.google.com"}


class GoogleError(Exception):
    """Signing in did not work. `code` tells the sign-in page what to say."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def enabled() -> bool:
    return bool(config.GOOGLE_CLIENT_ID and config.GOOGLE_CLIENT_SECRET)


def redirect_uri() -> str:
    """Must be listed exactly like this in the Google Cloud Console."""
    return f"{config.BASE_URL}/api/auth/google/callback"


def sign_in_url(state: str, nonce: str) -> str:
    """Where the browser goes to choose a Google account."""
    params = {"client_id": config.GOOGLE_CLIENT_ID, "redirect_uri": redirect_uri(), "response_type": "code",
              "scope": "openid email profile", "state": state, "nonce": nonce, "prompt": "select_account"}
    if config.ALLOWED_EMAIL_DOMAINS:
        params["hd"] = config.ALLOWED_EMAIL_DOMAINS[0]     # only a hint for the account chooser; checked below
    return f"{AUTH_URL}?{urlencode(params)}"


def exchange_code(code: str) -> dict:
    """The one-time code -> the contents of the ID token, asked directly from Google."""
    body = urlencode({"code": code, "client_id": config.GOOGLE_CLIENT_ID,
                      "client_secret": config.GOOGLE_CLIENT_SECRET, "redirect_uri": redirect_uri(),
                      "grant_type": "authorization_code"}).encode("ascii")
    request = urllib.request.Request(TOKEN_URL, data=body,
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            answer = json.load(response)
        return claims_of(answer["id_token"])
    except Exception as problem:            # no internet, a refused code, an unexpected answer
        raise GoogleError("failed") from problem


def claims_of(id_token: str) -> dict:
    """The middle part of the token (header.claims.signature) as a dictionary."""
    payload = id_token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def identity(claims: dict, nonce: str) -> dict:
    """Check the token and return {"email", "name"}; raises GoogleError."""
    if (claims.get("iss") not in ISSUERS or claims.get("aud") != config.GOOGLE_CLIENT_ID
            or float(claims.get("exp", 0)) < time.time() or claims.get("nonce") != nonce):
        raise GoogleError("failed")
    if claims.get("email_verified") not in (True, "true"):
        raise GoogleError("failed")
    email = str(claims.get("email", "")).strip().lower()
    if "@" not in email:
        raise GoogleError("failed")
    # Both the address and the Workspace of the account must belong to the university.
    workspace = str(claims.get("hd", ""))
    if config.ALLOWED_EMAIL_DOMAINS and not (in_allowed_domain(email.rsplit("@", 1)[1])
                                             and workspace and in_allowed_domain(workspace)):
        raise GoogleError("domain")
    name = " ".join(str(claims.get("name") or "").split())[:config.NAME_MAX]
    return {"email": email, "name": name or email.split("@")[0]}
