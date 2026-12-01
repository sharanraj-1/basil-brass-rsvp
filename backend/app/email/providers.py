"""Email transport adapters.

mock : records the email as SIMULATED; nothing leaves the machine. Replies are injected through the
       simulation endpoint (clearly labelled in the UI).
live : SMTP for sending, IMAP for reading the inbox (works with Gmail / Google Workspace app passwords,
       Outlook, Zoho, etc.). Requires EMAIL_MODE=live AND EMAIL_LIVE_ACKNOWLEDGED=true.
"""
from __future__ import annotations

import email
import imaplib
import logging
import re
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, parseaddr, parsedate_to_datetime
from typing import Optional

from ..config import settings

log = logging.getLogger("email.providers")

# RFC 2606 / 6761 reserved names: mail to these can never be real, so never attempt delivery.
RESERVED_DOMAINS = ("example.com", "example.org", "example.net")
RESERVED_TLDS = (".test", ".example", ".invalid", ".localhost")


class TransientSendError(Exception):
    """Provider temporarily unavailable - safe to retry."""


class PermanentSendError(Exception):
    """Provider rejected the message - do not retry."""


def blocked_reason(to_email: str) -> Optional[str]:
    domain = to_email.rsplit("@", 1)[-1].lower()
    if domain in RESERVED_DOMAINS or domain.endswith(RESERVED_TLDS):
        return f"reserved/sample domain '{domain}' - real delivery is impossible"
    allow = settings.live_recipient_allowlist
    if settings.live_email and allow and to_email.lower() not in allow and domain not in allow:
        return "recipient not in LIVE_RECIPIENT_ALLOWLIST"
    return None


@dataclass
class IncomingMail:
    message_id: str
    from_email: str
    subject: str
    body: str
    in_reply_to: str
    received_at: Optional[object] = None


def _oauth():
    from . import oauth  # imported lazily: needs the database, which password mode doesn't

    return oauth


def sender_address() -> str:
    """The address mail goes out from: the connected Google account in OAuth mode, else EMAIL_FROM_ADDRESS."""
    if settings.email_auth == "oauth":
        return (_oauth().account() or "").lower()
    return settings.email_from_address.lower()


def _smtp_login(server) -> None:
    if settings.email_auth == "oauth":
        address, token = _oauth().credentials()
        server.auth("XOAUTH2", lambda challenge=None: _oauth().xoauth2(address, token), initial_response_ok=True)
    else:
        server.login(settings.smtp_username, settings.smtp_password)


def _imap_login(imap) -> None:
    if settings.email_auth == "oauth":
        address, token = _oauth().credentials()
        imap.authenticate("XOAUTH2", lambda _: _oauth().xoauth2(address, token).encode())
    else:
        imap.login(settings.imap_username, settings.imap_password)


def _hosts() -> tuple[str, str]:
    if settings.email_auth == "oauth":
        return settings.smtp_host or "smtp.gmail.com", settings.imap_host or "imap.gmail.com"
    return settings.smtp_host, settings.imap_host


def send_live(*, to_email: str, subject: str, body: str, message_id: str, in_reply_to: Optional[str]) -> None:
    msg = EmailMessage()
    try:
        sender = sender_address()
    except Exception as exc:
        raise TransientSendError(f"Sending mailbox not available: {exc}") from exc
    if not sender:
        raise TransientSendError("No sending mailbox connected. Press Connect Gmail in the app.")
    msg["From"] = formataddr((settings.email_from_name, sender))
    msg["To"] = to_email
    msg["Subject"] = subject
    msg["Message-ID"] = message_id
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.set_content(body)
    try:
        host = _hosts()[0]
        if settings.smtp_use_ssl:
            server = smtplib.SMTP_SSL(host, settings.smtp_port, context=ssl.create_default_context(), timeout=30)
        else:
            server = smtplib.SMTP(host, settings.smtp_port, timeout=30)
            server.ehlo()
            server.starttls(context=ssl.create_default_context())
            server.ehlo()
        with server:
            _smtp_login(server)
            refused = server.send_message(msg)
        if refused:
            raise PermanentSendError(f"recipient refused: {refused}")
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError) as exc:
        code = getattr(exc, "smtp_code", 0) or 0
        if 400 <= code < 500:
            raise TransientSendError(str(exc)[:300]) from exc
        raise PermanentSendError(str(exc)[:300]) from exc
    except smtplib.SMTPAuthenticationError as exc:
        raise TransientSendError("Mailbox sign-in failed: " + ("connect Gmail again" if settings.email_auth == "oauth" else "check SMTP_USERNAME / SMTP_PASSWORD")) from exc
    except (smtplib.SMTPException, OSError) as exc:
        raise TransientSendError(f"{type(exc).__name__}: {str(exc)[:300]}") from exc
    except Exception as exc:  # OAuth token problems: retry later rather than lose the email
        if type(exc).__name__ == "OAuthError":
            raise TransientSendError(str(exc)[:300]) from exc
        raise


def _text_body(m: email.message.Message) -> str:
    if m.is_multipart():
        for part in m.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition", "")):
                payload = part.get_payload(decode=True) or b""
                return payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        for part in m.walk():  # html-only fallback: crude tag strip
            if part.get_content_type() == "text/html":
                import re

                html = (part.get_payload(decode=True) or b"").decode(part.get_content_charset() or "utf-8", errors="replace")
                return re.sub(r"<[^>]+>", " ", html)
        return ""
    payload = m.get_payload(decode=True) or b""
    return payload.decode(m.get_content_charset() or "utf-8", errors="replace")


_EVENT_TAG = re.compile(r"\[[A-Za-z0-9][A-Za-z0-9_\-]{0,63}\]")
_BOUNCE_FROM = re.compile(r"^(?:mailer-daemon|postmaster)@", re.I)


def is_event_mail(subject: str, sender: str, event_codes: set[str]) -> bool:
    """Replies keep our "[EV-01] ..." subject, so the tag must be one of OUR event codes (newsletters use
    tags like "[GitHub]" too). Bounces come from the mail system."""
    tags = {t[1:-1].upper() for t in _EVENT_TAG.findall(subject or "")}
    return bool(tags & event_codes) or bool(_BOUNCE_FROM.match(sender or ""))


def fetch_unseen(event_codes: set[str]) -> list[IncomingMail]:
    """Read unseen messages. Messages are marked seen only after the caller has stored them (see mark_seen)."""
    out: list[IncomingMail] = []
    with imaplib.IMAP4_SSL(_hosts()[1], settings.imap_port) as imap:
        _imap_login(imap)
        imap.select(settings.imap_folder)
        # Let the mail server find candidates (one search per event code, plus bounces) instead of walking every
        # unread message: a busy personal inbox would otherwise hit the provider's rate limits.
        found: set[bytes] = set()
        for crit in [("SUBJECT", f'"{c}"') for c in sorted(event_codes)] + [("FROM", '"mailer-daemon"'), ("FROM", '"postmaster"')]:
            typ, data = imap.uid("search", None, "UNSEEN", *crit)
            if typ == "OK":
                found.update((data[0] or b"").split())
        for uid in sorted(found, key=int)[-200:]:
            # Look at headers first. Only event mail and bounces are read; everything else in the mailbox
            # (e.g. the owner's personal email) is never downloaded, stored, or marked as read.
            typ, head = imap.uid("fetch", uid, "(BODY.PEEK[HEADER.FIELDS (SUBJECT FROM)])")
            if typ != "OK" or not head or not isinstance(head[0], tuple):
                continue
            h = email.message_from_bytes(head[0][1])
            if not is_event_mail(str(h.get("Subject", "")), parseaddr(h.get("From", ""))[1], event_codes):
                continue
            typ, msg_data = imap.uid("fetch", uid, "(BODY.PEEK[])")
            if typ != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                continue
            m = email.message_from_bytes(msg_data[0][1])
            mid = (m.get("Message-ID") or f"<imap-uid-{uid.decode()}@{_hosts()[1]}>").strip()
            try:
                received = parsedate_to_datetime(m.get("Date")) if m.get("Date") else None
            except Exception:
                received = None
            refs = " ".join(filter(None, [m.get("In-Reply-To", ""), m.get("References", "")]))
            out.append(IncomingMail(mid, parseaddr(m.get("From", ""))[1].lower(), str(m.get("Subject", "")), _text_body(m), refs, received))
            out[-1].uid = uid  # type: ignore[attr-defined]
    return out


def mark_seen(uids: list[bytes]) -> None:
    if not uids:
        return
    with imaplib.IMAP4_SSL(_hosts()[1], settings.imap_port) as imap:
        _imap_login(imap)
        imap.select(settings.imap_folder)
        for uid in uids:
            imap.uid("store", uid, "+FLAGS", "(\\Seen)")
