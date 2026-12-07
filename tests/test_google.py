"""Sign in with Google (app/google_auth.py), tested without internet: what Google answers is
made up in the test. The real Google was never asked; that needs the team's own keys (README)."""

import base64
import io
import json
import time
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app import config, google_auth
from app.main import app
from tests.conftest import become_student

CLIENT_ID = "test-client.apps.googleusercontent.com"


@pytest.fixture()
def google(monkeypatch):
    """Google sign-in switched on for the domain sdu.edu.kz. Returns google_says(**claims):
    what the ID token of the next sign-in holds."""
    monkeypatch.setattr(config, "GOOGLE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setattr(config, "GOOGLE_CLIENT_SECRET", "test-secret")
    monkeypatch.setattr(config, "ALLOWED_EMAIL_DOMAINS", ["sdu.edu.kz"])
    answer = {}

    def exchange(code: str) -> dict:
        assert code == "one-time-code"
        return dict(answer)

    monkeypatch.setattr(google_auth, "exchange_code", exchange)

    def google_says(**claims):
        answer.clear()
        answer.update(claims)
    return google_says


def token_claims(sent_nonce: str, **changes) -> dict:
    """A token as Google makes it for the sign-in that sent `sent_nonce`, with some changes."""
    claims = {"iss": "https://accounts.google.com", "aud": CLIENT_ID, "exp": time.time() + 600, "nonce": sent_nonce,
              "email": "aida@sdu.edu.kz", "email_verified": True, "hd": "sdu.edu.kz", "name": "Aida Test"}
    return {**claims, **changes}


def start(browser, account: str = "student", next_page: str = "/my-requests.html") -> dict:
    """Press "Sign in with Google": returns what the browser takes to Google."""
    response = browser.get("/api/auth/google/start", params={"for": account, "next": next_page},
                           follow_redirects=False)
    assert response.status_code == 303
    target = urlparse(response.headers["location"])
    assert f"{target.scheme}://{target.netloc}{target.path}" == google_auth.AUTH_URL
    return {key: values[0] for key, values in parse_qs(target.query).items()}


def back_from_google(browser, sent: dict, **params) -> str:
    """Google sends the browser back; returns the page the site sends it on to."""
    response = browser.get("/api/auth/google/callback",
                           params={"code": "one-time-code", "state": sent["state"], **params}, follow_redirects=False)
    assert response.status_code == 303
    return response.headers["location"]


def sign_in_as(browser, google, **claims) -> str:
    sent = start(browser)
    google(**token_claims(sent["nonce"], **claims))
    return back_from_google(browser, sent)


# ----------------------------------------------------------------- the button
def test_without_keys_there_is_no_button(client):
    assert client.get("/api/config").json()["googleSignIn"] is False
    answer = client.get("/api/auth/google/start", follow_redirects=False)
    assert answer.status_code == 404 and answer.json()["error"] == "Sign in with Google is not set up."


def test_the_button_leads_to_google(client, google):
    assert client.get("/api/config").json()["googleSignIn"] is True
    sent = start(client)
    assert sent["client_id"] == CLIENT_ID and sent["response_type"] == "code"
    assert sent["redirect_uri"] == f"{config.BASE_URL}/api/auth/google/callback"
    assert sent["scope"] == "openid email profile" and sent["hd"] == "sdu.edu.kz"
    assert sent["state"] and sent["nonce"] and sent["state"] != sent["nonce"]
    assert "test-secret" not in json.dumps(sent)                   # the secret never goes to the browser


# ------------------------------------------------------------------- students
def test_a_student_with_an_account_signs_in(client, google):
    become_student(client, "Aida Test", "aida@sdu.edu.kz")
    client.post("/api/student/logout")
    assert sign_in_as(client, google) == "/my-requests.html"
    me = client.get("/api/student/me").json()
    assert me["loggedIn"] and me["email"] == "aida@sdu.edu.kz"


def test_a_new_student_checks_the_name_and_agrees_first(client, google):
    assert sign_in_as(client, google, email="Dana@STU.sdu.edu.kz", name="Dana  Test") == "/student-login.html?mode=google"
    assert client.get("/api/student/me").json()["loggedIn"] is False         # no account yet
    assert client.get("/api/auth/google/pending").json() == {"email": "dana@stu.sdu.edu.kz", "name": "Dana Test"}

    refused = client.post("/api/auth/google/register", json={"name": "Dana Test"})
    assert refused.status_code == 400 and "agree" in refused.json()["error"]
    created = client.post("/api/auth/google/register", json={"name": "Dana T.", "consent": True}).json()
    assert created["next"] == "/my-requests.html" and created["email"] == "dana@stu.sdu.edu.kz"
    assert client.get("/api/student/me").json()["name"] == "Dana T."
    assert client.get("/api/auth/google/pending").status_code == 404         # used up

    client.post("/api/student/logout")                     # the next time it is a normal sign-in
    assert sign_in_as(client, google, email="dana@stu.sdu.edu.kz") == "/my-requests.html"


def test_registering_needs_a_sign_in_with_google_first(client, google):
    answer = client.post("/api/auth/google/register", json={"name": "Dana Test", "consent": True})
    assert answer.status_code == 400 and answer.json()["error"] == "Please sign in with Google again."


def test_a_switched_off_student_gets_no_way_in(client, google, login):
    become_student(client, "Aida Test", "aida@sdu.edu.kz")
    client.post("/api/student/logout")
    login("Admin")
    student = next(s for s in client.get("/api/students").json()["students"] if s["email"] == "aida@sdu.edu.kz")
    client.patch(f"/api/students/{student['id']}", json={"active": False})
    assert sign_in_as(client, google) == "/student-login.html?google=no_account"


# --------------------------------------------------------------------- checks
def test_only_google_accounts_of_the_university(client, google):
    for email, workspace in [("aida@gmail.com", None), ("aida@sdu.edu.kz", None), ("aida@sdu.edu.kz", "gmail.com"),
                             ("aida@sdu.edu.kz.evil.com", "sdu.edu.kz.evil.com")]:
        assert sign_in_as(client, google, email=email, hd=workspace) == "/student-login.html?google=domain", email


@pytest.mark.parametrize("change", [{"aud": "somebody-else"}, {"iss": "https://evil.example.com"},
                                    {"exp": time.time() - 10}, {"nonce": "another"}, {"email_verified": False},
                                    {"email": "not an address"}])
def test_a_token_that_does_not_fit_is_refused(client, google, change):
    assert sign_in_as(client, google, **change) == "/student-login.html?google=failed"
    assert client.get("/api/student/me").json()["loggedIn"] is False


def test_the_answer_must_come_back_to_the_same_browser(client, google):
    sent = start(client)
    google(**token_claims(sent["nonce"]))
    stranger = TestClient(app)                                 # never pressed the button
    assert back_from_google(stranger, sent) == "/student-login.html?google=failed"
    assert back_from_google(client, sent, state="made-up") == "/student-login.html?google=failed"
    assert back_from_google(client, sent) == "/student-login.html?google=failed"      # one try per start


def test_cancelled_at_google(client, google):
    sent = start(client)
    assert back_from_google(client, sent, error="access_denied") == "/student-login.html?google=cancelled"


def test_a_page_of_another_site_is_never_the_next_page(client, google):
    become_student(client, "Aida Test", "aida@sdu.edu.kz")
    client.post("/api/student/logout")
    sent = start(client, next_page="//evil.example.com/")
    google(**token_claims(sent["nonce"]))
    assert back_from_google(client, sent) == "/"


# ---------------------------------------------------------------------- staff
def test_staff_sign_in_only_into_an_account_of_the_admin(client, google, login):
    login("Admin")
    client.post("/api/staff", json={"name": "Dana Test", "email": "dana@sdu.edu.kz", "department": "IT"})
    browser = TestClient(app)
    sent = start(browser, "staff")
    google(**token_claims(sent["nonce"], email="dana@sdu.edu.kz"))
    assert back_from_google(browser, sent) == "/account.html"            # the temporary password comes first
    assert browser.get("/api/auth/me").json()["email"] == "dana@sdu.edu.kz"

    stranger = TestClient(app)
    sent = start(stranger, "staff")
    google(**token_claims(sent["nonce"], email="nobody@sdu.edu.kz"))
    assert back_from_google(stranger, sent) == "/department-login.html?google=no_account"
    assert stranger.get("/api/students").status_code == 401


# ------------------------------------------------------ talking to Google itself
def test_the_code_is_exchanged_at_google_with_the_secret(monkeypatch):
    monkeypatch.setattr(config, "GOOGLE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setattr(config, "GOOGLE_CLIENT_SECRET", "test-secret")
    claims = token_claims("n", email="aida@sdu.edu.kz")

    def part(data: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

    asked = []

    def urlopen(request, timeout):
        asked.append(request)
        return io.BytesIO(json.dumps({"id_token": f"{part({'alg': 'RS256'})}.{part(claims)}.signature"}).encode())

    monkeypatch.setattr(google_auth.urllib.request, "urlopen", urlopen)
    assert google_auth.exchange_code("one-time-code") == claims
    [request] = asked
    body = parse_qs(request.data.decode())
    assert request.full_url == google_auth.TOKEN_URL
    assert body["client_secret"] == ["test-secret"] and body["grant_type"] == ["authorization_code"]
    assert body["code"] == ["one-time-code"] and body["redirect_uri"] == [google_auth.redirect_uri()]

    def no_internet(request, timeout):
        raise OSError("network is unreachable")

    monkeypatch.setattr(google_auth.urllib.request, "urlopen", no_internet)
    with pytest.raises(google_auth.GoogleError) as problem:
        google_auth.exchange_code("one-time-code")
    assert problem.value.code == "failed"
