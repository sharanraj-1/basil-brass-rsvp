"""Google OAuth for the sending mailbox, with Google and the mail server faked."""
import base64
import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db import utcnow
from app.email import oauth, providers
from app.main import app


@pytest.fixture
def google(monkeypatch):
    monkeypatch.setattr(settings, "google_client_id", "cid.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "google_client_secret", "csecret")
    monkeypatch.setattr(settings, "email_auth", "oauth")
    calls = []
    idt = "x." + base64.urlsafe_b64encode(json.dumps({"email": "Sender@Gmail.com"}).encode()).decode().rstrip("=") + ".y"

    def post(url, data=None, timeout=None):
        calls.append((url, data))
        if data.get("grant_type") == "authorization_code":
            assert data["code"] == "good-code"
            return SimpleNamespace(status_code=200, json=lambda: {"access_token": "at1", "refresh_token": "rt1", "expires_in": 3600,
                                                                   "scope": "https://mail.google.com/ openid email", "id_token": idt}, text="")
        if data.get("grant_type") == "refresh_token":
            return SimpleNamespace(status_code=200, json=lambda: {"access_token": "at2", "expires_in": 3600}, text="")
        return SimpleNamespace(status_code=200, json=lambda: {}, text="")

    with patch("app.email.oauth.httpx.post", side_effect=post):
        yield calls


def _connect(c):
    url = c.get("/api/oauth/google/start").json()["url"]
    q = parse_qs(urlparse(url).query)
    assert q["scope"] == ["https://mail.google.com/ openid email"] and q["access_type"] == ["offline"]
    return c.get(f"/api/oauth/google/callback?code=good-code&state={q['state'][0]}", follow_redirects=False)


def test_connect_stores_token_and_rejects_forged_state(session, google):
    c = TestClient(app)
    forged = c.get("/api/oauth/google/callback?code=good-code&state=made-up", follow_redirects=False)
    assert forged.status_code in (302, 307) and "gmail_error" in forged.headers["location"]
    assert oauth.account() is None
    r = _connect(c)
    assert "gmail_connected=sender%40gmail.com" in r.headers["location"]
    assert oauth.account() == "sender@gmail.com"
    h = c.get("/api/health").json()
    assert h["email_account"] == "sender@gmail.com" and h["oauth_configured"]


def test_access_token_refreshes_when_expired(session, google):
    c = TestClient(app)
    _connect(c)
    assert oauth.credentials() == ("sender@gmail.com", "at1")
    from app.db import SessionLocal
    from app.models import OAuthToken
    with SessionLocal() as s:
        s.get(OAuthToken, "google").expires_at = utcnow() - timedelta(minutes=1)
        s.commit()
    assert oauth.credentials() == ("sender@gmail.com", "at2")


def test_send_uses_xoauth2_not_a_password(session, google):
    c = TestClient(app)
    _connect(c)
    seen = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None): seen["host"] = host
        def ehlo(self): pass
        def starttls(self, context=None): pass
        def auth(self, mech, fn, initial_response_ok=True): seen["auth"] = (mech, fn())
        def login(self, *a): raise AssertionError("password login used")
        def send_message(self, msg): seen["from"] = msg["From"]; return {}
        def __enter__(self): return self
        def __exit__(self, *a): pass

    with patch("app.email.providers.smtplib.SMTP", FakeSMTP):
        providers.send_live(to_email="guest@realmail.in", subject="[EV-1] Hi", body="b", message_id="<m@x>", in_reply_to=None)
    assert seen["host"] == "smtp.gmail.com"
    assert seen["auth"] == ("XOAUTH2", "user=sender@gmail.com\x01auth=Bearer at1\x01\x01")
    assert "sender@gmail.com" in seen["from"]


def test_no_account_means_retry_not_loss(session, google):
    with pytest.raises(providers.TransientSendError):
        providers.send_live(to_email="guest@realmail.in", subject="s", body="b", message_id="<m@x>", in_reply_to=None)


def test_disconnect_forgets_token(session, google):
    c = TestClient(app)
    _connect(c)
    assert c.post("/api/oauth/google/disconnect").json()["ok"]
    assert oauth.account() is None
    assert any(u == oauth.REVOKE_URL for u, _ in google)


def test_inbox_reader_only_touches_event_mail(monkeypatch):
    """A personal mailbox: unrelated mail is never downloaded or marked read."""
    monkeypatch.setattr(settings, "email_auth", "password")
    msgs = {
        b"1": (b"Subject: Lunch on Friday?\r\nFrom: friend@realmail.in\r\n\r\n", b"Subject: Lunch on Friday?\r\nFrom: friend@realmail.in\r\nMessage-ID: <p@x>\r\n\r\nprivate"),
        b"2": (b"Subject: Re: [EV-01] Invitation\r\nFrom: guest@realmail.in\r\n\r\n", b"Subject: Re: [EV-01] Invitation\r\nFrom: guest@realmail.in\r\nMessage-ID: <g@x>\r\n\r\nYes!"),
        b"4": (b"Subject: [GitHub] New sign-in\r\nFrom: noreply@github.com\r\n\r\n", b"x"),
        b"3": (b"Subject: Undeliverable\r\nFrom: mailer-daemon@googlemail.com\r\n\r\n", b"Subject: Undeliverable\r\nFrom: mailer-daemon@googlemail.com\r\nMessage-ID: <b@x>\r\n\r\nbounce"),
    }
    full_fetches = []
    searches = []

    class FakeIMAP:
        def __init__(self, *a): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def login(self, *a): pass
        def select(self, *a): pass
        def uid(self, cmd, *args):
            if cmd == "search":
                searches.append(args)
                return "OK", [b"1 2 3 4"]  # a loose server match: the header check must still filter
            uid, what = args
            if "HEADER.FIELDS" in what:
                return "OK", [(b"", msgs[uid][0])]
            full_fetches.append(uid)
            return "OK", [(b"", msgs[uid][1])]

    with patch("app.email.providers.imaplib.IMAP4_SSL", FakeIMAP):
        got = providers.fetch_unseen({"EV-01"})
    assert [m.message_id for m in got] == ["<g@x>", "<b@x>"]
    assert all(a[1] == "UNSEEN" for a in searches) and ("SUBJECT", '"EV-01"') == searches[0][2:]  # server-side search, never a full scan
    assert b"1" not in full_fetches and b"4" not in full_fetches  # personal mail, even "[GitHub]"-tagged, never downloaded
