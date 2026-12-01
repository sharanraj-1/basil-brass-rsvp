import io
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["LLM_ENABLED"] = "false"  # tests use the deterministic interpreter unless a test opts in
os.environ["EMAIL_MODE"] = "mock"
os.environ["RUN_WORKER_IN_API"] = "false"
os.environ["APP_ACCESS_TOKEN"] = ""
# Tests never read a developer's backend/.env values for these (real env vars win over .env).
for _k in ("LIVE_RECIPIENT_ALLOWLIST", "EMAIL_FROM_ADDRESS", "SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD", "IMAP_HOST", "IMAP_USERNAME", "IMAP_PASSWORD", "ANTHROPIC_API_KEY", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"):
    os.environ[_k] = ""
os.environ["EMAIL_LIVE_ACKNOWLEDGED"] = "false"
os.environ["EMAIL_AUTH"] = "password"

from app import config  # noqa: E402

config.reload_settings()

from app import db  # noqa: E402
from app.email.providers import IncomingMail  # noqa: E402

TEMPLATE = Path(r"C:\Users\vepam\Downloads\BasilBrass_Input_Template.xlsx")


@pytest.fixture(autouse=True)
def fresh_db(tmp_path):
    db.configure(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    db.init_db()
    yield


@pytest.fixture
def session():
    s = db.SessionLocal()
    yield s
    s.close()


def make_workbook(guests=None, event=None, *, guest_header=None, event_header=None, sheets=("Guests", "Event")) -> bytes:
    from openpyxl import Workbook

    guests = guests if guests is not None else [("G001", "Neha Joshi", "neha.joshi@example.com", "Yes")]
    event = event if event is not None else ("EV-01", "Annual Client Dinner", 60, "host@example.com", 15, 45)
    wb = Workbook()
    wb.remove(wb.active)
    if "Guests" in sheets:
        ws = wb.create_sheet("Guests")
        ws.append(guest_header or ["guest_id", "name", "email", "vip"])
        for g in guests:
            ws.append(list(g))
    if "Event" in sheets:
        ws = wb.create_sheet("Event")
        ws.append(event_header or ["event_id", "event_name", "venue_capacity", "host_email", "reminder_gap_minutes", "rsvp_window_minutes"])
        if event:
            ws.append(list(event))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


T0 = datetime(2026, 12, 1, 4, 30)  # 10:00 IST


def guests_n(n, vip_codes=()):
    return [(f"G{i:03d}", f"Guest {i}", f"guest{i}@mail.test", "Yes" if f"G{i:03d}" in vip_codes else "No") for i in range(1, n + 1)]


@pytest.fixture
def make_event(session):
    """Create + start an event at T0 and deliver invitations (mock). Returns the Event."""
    from app import engine
    from app.email import outbox
    from app.excel import parse_workbook

    def _make(guests=None, capacity=60, gap=15, window=45, code="EV-01", start=True):
        content = make_workbook(guests or guests_n(5), (code, "Annual Client Dinner", capacity, "host@example.com", gap, window))
        res = parse_workbook(content, "t.xlsx")
        assert res.ok, [str(e) for e in res.errors]
        ev = engine.create_event(session, res, "t.xlsx")
        session.commit()
        if start:
            engine.start_event(session, ev, T0)
            session.commit()
            deliver(session, T0)
        return ev

    return _make


def deliver(session, now):
    """Run the outbox dispatcher as if the clock were `now`."""
    from unittest.mock import patch

    from app.email import outbox

    with patch("app.email.outbox.utcnow", return_value=now):
        outbox.dispatch_due(session)
    session.expire_all()


_counter = [0]


def reply(session, ev, guest_code, text, at, *, subject=None, message_id=None, from_email=None):
    from app import engine
    from app.models import Guest

    g = next(x for x in ev.guests if x.guest_code == guest_code)
    _counter[0] += 1
    mail = IncomingMail(message_id=message_id or f"<r{_counter[0]}@guest.test>", from_email=from_email or g.email,
                        subject=subject or f"Re: [{ev.event_code}] Invitation", body=text, in_reply_to="", received_at=at)
    rec = engine.handle_inbound(session, mail, at, source="test")
    session.commit()
    session.refresh(g)
    return rec, g


def outbound(session, **filters):
    from sqlalchemy import select

    from app.models import OutboundEmail

    q = select(OutboundEmail)
    for k, v in filters.items():
        q = q.where(getattr(OutboundEmail, k) == v)
    return session.scalars(q.order_by(OutboundEmail.id)).all()


def run_until(session, ev, end, step_minutes=1):
    """Advance the clock minute by minute: tick + dispatch, like the worker does."""
    from app import engine

    t = T0
    while t <= end:
        engine.tick(session, t)
        deliver(session, t)
        t += timedelta(minutes=step_minutes)
    session.refresh(ev)
