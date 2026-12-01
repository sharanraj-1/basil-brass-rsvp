"""Google OAuth 2.0 for the sending mailbox: no password is ever stored.

Flow: the host clicks "Connect Gmail" -> Google's consent page -> /api/oauth/google/callback with a one-time code
-> we exchange it for a refresh token (stored in the database) -> short-lived access tokens are minted from it
whenever we send (SMTP) or read (IMAP), both using the XOAUTH2 mechanism. Disconnecting deletes the token;
the user can also revoke access any time at myaccount.google.com/permissions.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from datetime import timedelta
from typing import Optional
from urllib.parse import urlencode

import httpx
from sqlalchemy import select

from ..config import settings
from ..db import SessionLocal, utcnow
from ..models import OAuthToken

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
SCOPES = "https://mail.google.com/ openid email"  # full Gmail scope is the one SMTP/IMAP XOAUTH2 accepts
PROVIDER = "google"

STATE_MAX_AGE = 600


def _sign(msg: str) -> str:
    return hmac.new(settings.google_client_secret.encode(), msg.encode(), hashlib.sha256).hexdigest()[:32]


def _new_state() -> str:
    msg = f"{int(time.time())}.{secrets.token_urlsafe(12)}"
    return f"{msg}.{_sign(msg)}"


def _state_ok(state: str) -> bool:
    try:
        ts, nonce, sig = state.split(".")
        return hmac.compare_digest(sig, _sign(f"{ts}.{nonce}")) and 0 <= time.time() - int(ts) <= STATE_MAX_AGE
    except ValueError:
        return False


class OAuthError(Exception):
    pass


def configured() -> bool:
    return bool(settings.google_client_id and settings.google_client_secret)


def start_url() -> str:
    if not configured():
        raise OAuthError("Add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET to backend/.env first.")
    state = _new_state()
    return AUTH_URL + "?" + urlencode({
        "client_id": settings.google_client_id, "redirect_uri": settings.oauth_redirect_url, "response_type": "code",
        "scope": SCOPES, "access_type": "offline", "prompt": "consent", "state": state, "include_granted_scopes": "true",
    })


def _email_from_id_token(id_token: str) -> str:
    # Received directly from Google's token endpoint over TLS, so the payload can be read without re-verifying it.
    payload = id_token.split(".")[1]
    data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    return str(data.get("email", "")).lower()


def finish(code: str, state: str) -> str:
    """Exchange the one-time code; store the refresh token. Returns the connected address."""
    if not state or not _state_ok(state):
        raise OAuthError("This sign-in link expired or was not started here. Press Connect Gmail again.")
    r = httpx.post(TOKEN_URL, data={"code": code, "client_id": settings.google_client_id, "client_secret": settings.google_client_secret,
                                    "redirect_uri": settings.oauth_redirect_url, "grant_type": "authorization_code"}, timeout=20)
    if r.status_code != 200:
        raise OAuthError(f"Google refused the sign-in: {r.text[:200]}")
    tok = r.json()
    if "https://mail.google.com/" not in tok.get("scope", ""):
        raise OAuthError("Gmail access was not granted. Tick the Gmail permission on Google's screen.")
    if not tok.get("refresh_token"):
        raise OAuthError("Google did not return a long-lived token. Remove the app at myaccount.google.com/permissions and connect again.")
    email = _email_from_id_token(tok.get("id_token", ""))
    with SessionLocal() as s:
        row = s.get(OAuthToken, PROVIDER) or OAuthToken(provider=PROVIDER)
        row.email, row.refresh_token = email, tok["refresh_token"]
        row.access_token, row.expires_at = tok.get("access_token"), utcnow() + timedelta(seconds=int(tok.get("expires_in", 3600)) - 120)
        row.connected_at = utcnow()
        s.add(row)
        s.commit()
    return email


def account() -> Optional[str]:
    with SessionLocal() as s:
        row = s.get(OAuthToken, PROVIDER)
        return row.email if row else None


def disconnect() -> None:
    with SessionLocal() as s:
        row = s.get(OAuthToken, PROVIDER)
        if not row:
            return
        try:
            httpx.post(REVOKE_URL, data={"token": row.refresh_token}, timeout=10)
        except httpx.HTTPError:
            pass  # still forget it locally; the user can revoke at myaccount.google.com/permissions
        s.delete(row)
        s.commit()


def credentials() -> tuple[str, str]:
    """(address, fresh access token) for the connected mailbox."""
    with SessionLocal() as s:
        row = s.scalar(select(OAuthToken).where(OAuthToken.provider == PROVIDER))
        if not row:
            raise OAuthError("No Gmail account connected. Press Connect Gmail in the app.")
        if not row.access_token or not row.expires_at or row.expires_at <= utcnow():
            r = httpx.post(TOKEN_URL, data={"client_id": settings.google_client_id, "client_secret": settings.google_client_secret,
                                            "refresh_token": row.refresh_token, "grant_type": "refresh_token"}, timeout=20)
            if r.status_code != 200:
                raise OAuthError(f"Could not refresh Gmail access ({r.status_code}). Connect Gmail again.")
            tok = r.json()
            row.access_token = tok["access_token"]
            row.expires_at = utcnow() + timedelta(seconds=int(tok.get("expires_in", 3600)) - 120)
            s.commit()
        return row.email, row.access_token


def xoauth2(address: str, token: str) -> str:
    return f"user={address}\x01auth=Bearer {token}\x01\x01"
