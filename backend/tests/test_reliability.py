"""Scenarios 30-33, 36 plus allocation properties."""
import random
import threading
from datetime import datetime, timedelta
from unittest.mock import patch

from sqlalchemy import select

from app import db, engine
from app.allocation import Claim, allocate
from app.config import settings
from app.email import outbox, providers
from app.email.providers import IncomingMail
from app.models import Event, EventStatus, GuestStatus as GS, InboundEmail, OutboundKind, OutboundStatus

from .conftest import T0, deliver, guests_n, outbound, reply, run_until

M = lambda n: timedelta(minutes=n)  # noqa: E731


def test_30_duplicate_inbound_processed_once(session, make_event):
    ev = make_event()
    reply(session, ev, "G001", "maybe", T0 + M(2), message_id="<dup@x>")
    reply(session, ev, "G001", "maybe", T0 + M(2), message_id="<dup@x>")
    assert len(session.scalars(select(InboundEmail)).all()) == 1
    assert len(outbound(session, kind=OutboundKind.CLARIFICATION)) == 1


def test_31_duplicate_job_execution(session, make_event):
    ev = make_event(guests=guests_n(3), gap=10, window=60)
    for _ in range(3):  # the same tick running three times (e.g. two workers + a retry)
        engine.tick(session, T0 + M(10))
    assert len(outbound(session, kind=OutboundKind.REMINDER)) == 3  # one per guest, not nine
    deliver(session, T0 + M(10))
    deliver(session, T0 + M(10))
    assert all(o.status == OutboundStatus.SIMULATED for o in outbound(session, kind=OutboundKind.REMINDER))
    # Finalisation twice -> one report
    engine.finalize_event(session, ev, T0 + M(60))
    session.commit()
    assert not engine.finalize_event(session, ev, T0 + M(61))
    assert len(outbound(session, kind=OutboundKind.FINAL_REPORT)) == 1


def test_32_provider_outage_retries_then_succeeds(session, make_event, monkeypatch):
    ev = make_event(guests=[("G001", "A", "a@realmail.in", "No"), ("G002", "B", "b@realmail.in", "No")], start=False)
    monkeypatch.setattr(settings, "email_mode", "live")
    monkeypatch.setattr(settings, "email_live_acknowledged", True)
    for k in ["email_from_address", "smtp_host", "smtp_username", "smtp_password", "imap_host", "imap_username", "imap_password"]:
        monkeypatch.setattr(settings, k, "x@mail.test" if "address" in k else "x")
    engine.start_event(session, ev, T0)
    session.commit()
    calls = {"n": 0}

    def flaky(**kw):
        calls["n"] += 1
        if calls["n"] <= 2:  # outage during the first pass only
            raise providers.TransientSendError("SMTP down")

    with patch("app.email.providers.send_live", side_effect=flaky):
        deliver(session, T0)
        rows = outbound(session, kind=OutboundKind.INVITATION)
        assert all(r.status == OutboundStatus.RETRY for r in rows)
        assert all(r.next_attempt_at > T0 for r in rows)
        deliver(session, T0 + M(5))
    rows = outbound(session, kind=OutboundKind.INVITATION)
    assert all(r.status == OutboundStatus.SENT for r in rows)
    assert all(g.invitation_delivered for g in ev.guests)


def test_32b_permanent_failure_and_reserved_domain_block(session, make_event, monkeypatch):
    ev = make_event(guests=[("G001", "A", "a@example.com", "No"), ("G002", "B", "b@realmail.in", "No")], start=False)
    monkeypatch.setattr(settings, "email_mode", "live")
    monkeypatch.setattr(settings, "email_live_acknowledged", True)
    for k in ["email_from_address", "smtp_host", "smtp_username", "smtp_password", "imap_host", "imap_username", "imap_password"]:
        monkeypatch.setattr(settings, k, "x@mail.test" if "address" in k else "x")
    engine.start_event(session, ev, T0)
    session.commit()
    with patch("app.email.providers.send_live", side_effect=providers.PermanentSendError("550 no such user")) as sl:
        deliver(session, T0)
    st = {o.to_email: o.status for o in outbound(session, kind=OutboundKind.INVITATION)}
    assert st == {"a@example.com": OutboundStatus.BLOCKED, "b@realmail.in": OutboundStatus.FAILED}
    assert sl.call_count == 1  # the sample address was never handed to the provider


def test_33_restart_mid_send_and_mid_schedule(session, make_event):
    ev = make_event(guests=guests_n(2), gap=10, window=30, start=False)
    engine.start_event(session, ev, T0)
    session.commit()
    row = outbound(session, kind=OutboundKind.INVITATION)[0]
    outbox._claim(session, row.id)  # worker claimed it, then the process died
    with patch("app.email.outbox.utcnow", return_value=datetime.utcnow() + timedelta(hours=1)):
        assert outbox.recover_stuck(session) == 1
    session.commit()
    session.refresh(row)
    assert row.status == OutboundStatus.UNKNOWN  # not blindly resent
    outbox.resend(session, row)
    session.commit()
    deliver(session, T0)
    assert all(o.status == OutboundStatus.SIMULATED for o in outbound(session, kind=OutboundKind.INVITATION))
    # "restart": a brand-new session picks up the schedule purely from DB state
    s2 = db.SessionLocal()
    ev2 = s2.scalar(select(Event))
    engine.tick(s2, T0 + M(10))
    s2.commit()
    assert len(outbound(s2, kind=OutboundKind.REMINDER)) == 2
    engine.tick(s2, T0 + M(31))
    s2.commit()
    s2.refresh(ev2)
    assert ev2.status == EventStatus.CLOSED
    s2.close()


def test_36_concurrent_replies_for_last_seat(session, make_event):
    ev = make_event(guests=guests_n(3), capacity=2)
    reply(session, ev, "G001", "yes", T0 + M(1))
    # G002 replied first (by timestamp) but its email is processed after G003's.
    msgs = {"G003": T0 + M(5, ), "G002": T0 + M(4)}
    results = []

    def worker(code):
        s = db.SessionLocal()
        e = s.get(Event, ev.id)
        g = next(x for x in e.guests if x.guest_code == code)
        m = IncomingMail(f"<c-{code}@x>", g.email, "Re: [EV-01] Invitation", "Yes I'll be there", "", msgs[code])
        for _ in range(20):
            try:
                engine.handle_inbound(s, m, msgs[code])
                s.commit()
                break
            except Exception:
                s.rollback()
        results.append(code)
        s.close()

    ts = [threading.Thread(target=worker, args=(c,)) for c in ("G003", "G002")]
    [t.start() for t in ts]
    [t.join() for t in ts]
    session.expire_all()
    run_until(session, ev, T0 + M(45))
    st = {g.guest_code: g.status for g in ev.guests}
    assert st == {"G001": GS.CONFIRMED, "G002": GS.CONFIRMED, "G003": GS.WAITLISTED}


def test_allocation_never_exceeds_capacity_randomised():
    rnd = random.Random(7)
    for _ in range(500):
        cap = rnd.randint(1, 30)
        claims = [Claim(i, f"G{i:03d}", rnd.random() < 0.2, rnd.randint(1, 5), datetime(2026, 1, 1) + timedelta(seconds=rnd.randint(0, 999)))
                  for i in range(rnd.randint(0, 25))]
        out = allocate(claims, cap)
        size = {c.guest_id: c.party_size for c in claims}
        assert sum(size[d.guest_id] for d in out if d.seated) <= cap
        assert len(out) == len(claims)


def test_allocation_party_never_split_and_vip_party_too_big():
    t = datetime(2026, 1, 1)
    claims = [Claim(1, "G001", False, 3, t), Claim(2, "G002", False, 1, t + timedelta(1)), Claim(3, "G003", True, 9, t + timedelta(2))]
    out = allocate(claims, 2)
    assert {d.guest_id: d.seated for d in out} == {3: False, 1: False, 2: True}
    assert "larger than the venue capacity" in out[0].reason


def test_reminder_queued_then_guest_replies_is_not_sent(session, make_event):
    ev = make_event(guests=guests_n(1), gap=10, window=60)
    engine.tick(session, T0 + M(10))  # reminder queued
    session.commit()
    reply(session, ev, "G001", "Sorry, I cannot attend.", T0 + M(10))  # decline lands before dispatch
    deliver(session, T0 + M(10))
    (rem,) = outbound(session, kind=OutboundKind.REMINDER)
    assert rem.status == OutboundStatus.BLOCKED and rem.sent_at is None


def test_final_report_waits_for_retrying_escalation(session, make_event):
    ev = make_event(guests=guests_n(2, vip_codes=("G001",)), window=30)
    engine.tick(session, T0 + M(30))  # close: escalation + report queued
    session.commit()
    esc = outbound(session, kind=OutboundKind.ESCALATION)[0]
    esc.status, esc.next_attempt_at = OutboundStatus.RETRY, T0 + M(32)  # provider hiccup on the escalation
    session.commit()
    deliver(session, T0 + M(31))
    assert outbound(session, kind=OutboundKind.FINAL_REPORT)[0].status == OutboundStatus.QUEUED
    deliver(session, T0 + M(32))
    esc, rep = outbound(session, kind=OutboundKind.ESCALATION)[0], outbound(session, kind=OutboundKind.FINAL_REPORT)[0]
    assert esc.status == rep.status == OutboundStatus.SIMULATED and esc.id < rep.id
