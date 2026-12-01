"""Core business rules. Deterministic; the LLM never decides anything here.

All functions take an explicit `now` so tests can drive time.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import report as report_mod
from .allocation import Claim, allocate
from .audit import audit
from .config import settings
from .email import templates
from .email.outbox import enqueue
from .email import providers
from .email.providers import IncomingMail
from .excel import ParseResult
from .interpreter import interpret, strip_quoted
from .models import (
    Escalation, Event, EventReport, EventStatus, Guest, GuestStatus as GS, InboundEmail, InboundMatch,
    OutboundEmail, OutboundKind, OutboundStatus,
)

log = logging.getLogger("engine")


class InvalidTransition(Exception):
    pass


# Allowed guest state transitions. Anything else raises.
TRANSITIONS: dict[str, set[str]] = {
    GS.PENDING: {GS.INVITED},
    GS.INVITED: {GS.ATTENDING, GS.DECLINED, GS.CLARIFICATION_PENDING, GS.NOT_ATTENDING, GS.NO_REPLY},
    GS.ATTENDING: {GS.ATTENDING, GS.DECLINED, GS.CLARIFICATION_PENDING, GS.CONFIRMED, GS.WAITLISTED},
    GS.DECLINED: {GS.ATTENDING, GS.DECLINED, GS.CLARIFICATION_PENDING},
    GS.CLARIFICATION_PENDING: {GS.ATTENDING, GS.DECLINED, GS.NOT_ATTENDING},
    GS.NOT_ATTENDING: {GS.ATTENDING, GS.DECLINED, GS.NOT_ATTENDING},
    GS.CONFIRMED: set(),
    GS.WAITLISTED: set(),
    GS.NO_REPLY: set(),
}


def set_status(s: Session, guest: Guest, new: str, reason: str, actor: str = "system") -> None:
    old = guest.status
    if new not in TRANSITIONS.get(old, set()):
        raise InvalidTransition(f"{guest.guest_code}: {old} -> {new} is not allowed")
    guest.status = new
    guest.status_reason = reason
    audit(s, actor, "state_transition", event_id=guest.event_id, guest_id=guest.id, guest=guest.guest_code, **{"from": old, "to": new, "reason": reason})


# --------------------------------------------------------------------------- event setup

def create_event(s: Session, parsed: ParseResult, filename: str) -> Event:
    assert parsed.ok and parsed.event
    pe = parsed.event
    if s.scalar(select(Event.id).where(Event.event_code == pe.event_code)):
        raise ValueError(f"An event with ID '{pe.event_code}' already exists. Use a new event ID for a new event.")
    ev = Event(
        event_code=pe.event_code, name=pe.name, venue_capacity=pe.venue_capacity, host_email=pe.host_email,
        reminder_gap_minutes=pe.reminder_gap_minutes, rsvp_window_minutes=pe.rsvp_window_minutes,
        source_filename=filename, upload_warnings=[str(w) for w in parsed.warnings],
    )
    s.add(ev)
    s.flush()
    for g in parsed.guests:
        s.add(Guest(event_id=ev.id, guest_code=g.guest_code, name=g.name, email=g.email, is_vip=g.is_vip))
    audit(s, "host", "event_created", event_id=ev.id, event=pe.event_code, guests=len(parsed.guests), filename=filename)
    s.flush()
    return ev


def start_event(s: Session, ev: Event, now: datetime) -> int:
    """Queue one invitation per guest and open the RSVP window. Idempotent."""
    res = s.execute(update(Event).where(Event.id == ev.id, Event.status == EventStatus.DRAFT).values(
        status=EventStatus.ACTIVE, started_at=now, closes_at=now + timedelta(minutes=ev.rsvp_window_minutes)))
    if res.rowcount != 1:
        raise ValueError(f"Event {ev.event_code} has already been started.")
    s.refresh(ev)
    n = 0
    for g in ev.guests:
        subject, body = templates.invitation(ev, g)
        if enqueue(s, key=f"{ev.event_code}:{g.guest_code}:{OutboundKind.INVITATION}", kind=OutboundKind.INVITATION,
                   to_email=g.email, subject=subject, body=body, event_id=ev.id, guest_id=g.id):
            n += 1
        set_status(s, g, GS.INVITED, "Invitation queued")
    audit(s, "host", "event_started", event_id=ev.id, invitations=n, closes_at=ev.closes_at.isoformat())
    return n


# --------------------------------------------------------------------------- scheduled work

def _delivered(s: Session, key: str) -> bool:
    st = s.scalar(select(OutboundEmail.status).where(OutboundEmail.idempotency_key == key))
    return st in OutboundStatus.DELIVERED


def send_due_reminders(s: Session, ev: Event, now: datetime) -> int:
    if ev.status != EventStatus.ACTIVE or now >= ev.closes_at:
        return 0
    gap = timedelta(minutes=ev.reminder_gap_minutes)
    n = 0
    for g in ev.guests:
        if g.status != GS.INVITED or g.do_not_contact or not g.invitation_delivered:
            continue
        if g.reminders_sent >= settings.max_reminders:
            continue
        # The previous email (invitation or last reminder) must have actually gone out before we count the gap.
        prev_key = f"{ev.event_code}:{g.guest_code}:" + (OutboundKind.INVITATION if g.reminders_sent == 0 else f"{OutboundKind.REMINDER}:{g.reminders_sent}")
        if not _delivered(s, prev_key) or g.last_contacted_at is None or now < g.last_contacted_at + gap:
            continue
        num = g.reminders_sent + 1
        subject, body = templates.reminder(ev, g, num)
        if enqueue(s, key=f"{ev.event_code}:{g.guest_code}:{OutboundKind.REMINDER}:{num}", kind=OutboundKind.REMINDER,
                   to_email=g.email, subject=subject, body=body, event_id=ev.id, guest_id=g.id):
            g.reminders_sent = num
            audit(s, "worker", "reminder_queued", event_id=ev.id, guest_id=g.id, number=num)
            n += 1
    return n


def finalize_event(s: Session, ev: Event, now: datetime) -> bool:
    """Close the RSVP window: resolve every guest, allocate seats, escalate VIPs, queue the report.

    Runs in one transaction. The conditional UPDATE makes it safe if two workers try at once.
    """
    res = s.execute(update(Event).where(Event.id == ev.id, Event.status == EventStatus.ACTIVE).values(status=EventStatus.CLOSING))
    if res.rowcount != 1:
        return False
    s.refresh(ev)
    ev.closed_at = now
    for g in ev.guests:
        if g.status == GS.INVITED:
            set_status(s, g, GS.NO_REPLY, "No reply by the time the RSVP window closed")
        elif g.status == GS.CLARIFICATION_PENDING:
            set_status(s, g, GS.NOT_ATTENDING, "No clear answer after the clarification email; counted as not attending")

    attending = [g for g in ev.guests if g.status == GS.ATTENDING]
    claims = [Claim(g.id, g.guest_code, g.is_vip, g.party_size, g.reply_order_at or g.last_reply_at or now) for g in attending]
    by_id = {g.id: g for g in attending}
    for d in allocate(claims, ev.venue_capacity):
        g = by_id[d.guest_id]
        if d.seated:
            set_status(s, g, GS.CONFIRMED, d.reason)
        else:
            set_status(s, g, GS.WAITLISTED, d.reason)
            if not g.do_not_contact:
                subject, body = templates.waitlist(ev, g)
                enqueue(s, key=f"{ev.event_code}:{g.guest_code}:{OutboundKind.WAITLIST}", kind=OutboundKind.WAITLIST,
                        to_email=g.email, subject=subject, body=body, event_id=ev.id, guest_id=g.id)
    seated = sum(g.party_size for g in ev.guests if g.status == GS.CONFIRMED)
    assert seated <= ev.venue_capacity, "capacity invariant violated"

    escalated: list[str] = []
    for g in ev.guests:
        if g.is_vip and g.status == GS.NO_REPLY:
            subject, body = templates.escalation(ev, g)
            row = enqueue(s, key=f"{ev.event_code}:{g.guest_code}:{OutboundKind.ESCALATION}", kind=OutboundKind.ESCALATION,
                          to_email=ev.host_email, subject=subject, body=body, event_id=ev.id, guest_id=None)
            s.add(Escalation(event_id=ev.id, guest_id=g.id, reason="VIP did not reply before the RSVP window closed", outbound_id=row.id if row else None))
            audit(s, "system", "vip_escalated", event_id=ev.id, guest_id=g.id, guest=g.guest_code)
            escalated.append(g.guest_code)

    body, data = report_mod.build_report(ev, escalated)
    s.add(EventReport(event_id=ev.id, body=body, data=data, generated_at=now))
    enqueue(s, key=f"{ev.event_code}:{OutboundKind.FINAL_REPORT}", kind=OutboundKind.FINAL_REPORT, to_email=ev.host_email,
            subject=f"[{ev.event_code}] Final headcount", body=body, event_id=ev.id)
    ev.status = EventStatus.CLOSED
    audit(s, "system", "event_closed", event_id=ev.id, headcount=data["totals"]["total_headcount"], escalations=escalated)
    return True


def tick(s: Session, now: datetime) -> dict[str, int]:
    """One pass of time-based work across all active events."""
    stats = {"reminders": 0, "closed": 0}
    for ev in s.scalars(select(Event).where(Event.status == EventStatus.ACTIVE)).all():
        if now >= ev.closes_at:
            if finalize_event(s, ev, now):
                stats["closed"] += 1
        else:
            stats["reminders"] += send_due_reminders(s, ev, now)
        s.commit()
    return stats


# --------------------------------------------------------------------------- inbound replies

CODE_IN_SUBJECT = re.compile(r"\[([A-Za-z0-9][A-Za-z0-9_\-]{0,63})\]")
AUTO_REPLY = re.compile(r"out of (?:the )?office|automatic reply|auto(?:matic)?[- ]?reply|autoreply|on vacation", re.I)
BOUNCE_FROM = re.compile(r"^(?:mailer-daemon|postmaster)@", re.I)
BOUNCE_SUBJ = re.compile(r"undeliver|delivery status notification|delivery has failed|returned mail|failure notice", re.I)
MSGID = re.compile(r"<[^<>\s]+@[^<>\s]+>")


def _match(s: Session, mail: IncomingMail) -> tuple[Optional[Event], Optional[Guest], str]:
    # 1) Thread headers referencing one of our Message-IDs (most reliable)
    for mid in MSGID.findall(mail.in_reply_to or ""):
        out = s.scalar(select(OutboundEmail).where(OutboundEmail.message_id == mid))
        if out and out.guest_id:
            g = s.get(Guest, out.guest_id)
            if g and g.email == mail.from_email:
                return g.event, g, "thread"
            return None, None, "thread-sender-mismatch"
    # 2) Event ID in subject + sender address
    m = CODE_IN_SUBJECT.search(mail.subject or "")
    if m:
        ev = s.scalar(select(Event).where(Event.event_code == m.group(1)))
        if ev:
            g = s.scalar(select(Guest).where(Guest.event_id == ev.id, Guest.email == mail.from_email))
            if g:
                return ev, g, "subject+sender"
            return None, None, "sender-not-on-guest-list"
    # 3) Sender only, if they are on exactly one open event
    guests = s.scalars(select(Guest).join(Event).where(Guest.email == mail.from_email, Event.status == EventStatus.ACTIVE)).all()
    if len(guests) == 1:
        return guests[0].event, guests[0], "sender-only"
    return None, None, "ambiguous-sender" if guests else "unknown-sender"


def handle_inbound(s: Session, mail: IncomingMail, now: datetime, source: str = "imap") -> InboundEmail:
    existing = s.scalar(select(InboundEmail).where(InboundEmail.message_id == mail.message_id))
    if existing:
        return existing  # duplicate webhook / re-polled message: processed exactly once
    received = mail.received_at if isinstance(mail.received_at, datetime) else now
    if received.tzinfo is not None:
        received = received.astimezone(timezone.utc).replace(tzinfo=None)
    received = min(received, now)  # a sender's clock can't put a reply in the future
    rec = InboundEmail(message_id=mail.message_id, from_email=mail.from_email.lower(), subject=mail.subject or "", raw_body=mail.body or "",
                       reply_text=strip_quoted(mail.body or ""), in_reply_to=mail.in_reply_to, received_at=received, source=source)
    s.add(rec)
    s.flush()

    if BOUNCE_FROM.match(rec.from_email) or BOUNCE_SUBJ.search(rec.subject):
        rec.match_status = InboundMatch.BOUNCE
        hits = [m for m in MSGID.findall((mail.in_reply_to or "") + " " + (mail.body or ""))]
        for mid in hits:
            out = s.scalar(select(OutboundEmail).where(OutboundEmail.message_id == mid))
            if out:
                out.status = OutboundStatus.BOUNCED
                out.last_error = f"Bounce received: {rec.subject[:200]}"
                rec.event_id = out.event_id
                if out.guest_id:
                    g = s.get(Guest, out.guest_id)
                    g.delivery_failed = True
                    rec.guest_id = g.id
                audit(s, "worker", "email_bounced", event_id=out.event_id, guest_id=out.guest_id, outbound_id=out.id)
        rec.decision = f"Delivery failure notice ({len(hits)} referenced message(s))"
        rec.processed_at = now
        return rec

    # A copy of an email we sent (e.g. when the sending mailbox is also a guest) is never a reply.
    if s.scalar(select(OutboundEmail.id).where(OutboundEmail.message_id == mail.message_id)):
        rec.match_status, rec.decision, rec.processed_at = InboundMatch.IGNORED, "Copy of an email we sent", now
        return rec
    # Other mail from our own address counts only if it answers one of our emails (the mailbox owner replying as a guest).
    own = providers.sender_address() if settings.live_email else settings.email_from_address.lower()
    answers_us = any(s.scalar(select(OutboundEmail.id).where(OutboundEmail.message_id == mid)) for mid in MSGID.findall(mail.in_reply_to or ""))
    if own and rec.from_email == own and not answers_us:
        rec.match_status, rec.decision, rec.processed_at = InboundMatch.IGNORED, "Our own outgoing address", now
        return rec

    ev, g, method = _match(s, mail)
    rec.match_method = method
    if not g:
        rec.match_status = InboundMatch.UNMATCHED
        rec.decision = f"Not matched to a guest ({method}); no RSVP changed"
        rec.processed_at = now
        audit(s, "worker", "inbound_unmatched", from_email=rec.from_email, subject=rec.subject[:200], method=method)
        return rec
    rec.event_id, rec.guest_id = ev.id, g.id
    # Lock the event row so a reply and the window closing never interleave (PostgreSQL; SQLite serialises writes anyway).
    s.refresh(ev, with_for_update=True)
    s.refresh(g)

    if AUTO_REPLY.search(rec.subject):
        rec.match_status, rec.decision, rec.processed_at = InboundMatch.IGNORED, "Automatic / out-of-office reply; not treated as an RSVP", now
        return rec
    if ev.status == EventStatus.DRAFT:
        rec.match_status, rec.decision, rec.processed_at = InboundMatch.NOT_ACTIVE, "Event not started; reply stored only", now
        return rec
    if ev.status != EventStatus.ACTIVE or received >= ev.closes_at:
        rec.match_status = InboundMatch.LATE
        rec.decision = "Arrived after the RSVP window closed; stored for the host, final report unchanged"
        rec.processed_at = now
        audit(s, "worker", "late_reply", event_id=ev.id, guest_id=g.id, guest=g.guest_code)
        return rec

    rec.match_status = InboundMatch.MATCHED
    result = interpret(rec.reply_text or rec.raw_body, guest_name=g.name, event_name=ev.name, previous_state=g.status)
    rec.interpretation = result.data.model_dump() | {"validation_notes": result.validation_notes}
    rec.interpreter = result.interpreter
    audit(s, "ai", "reply_interpreted", event_id=ev.id, guest_id=g.id, interpreter=result.interpreter, result=rec.interpretation)
    rec.decision = apply_reply(s, ev, g, result.data, received, inbound=rec)
    rec.processed_at = now
    return rec


def apply_reply(s: Session, ev: Event, g: Guest, it, received: datetime, inbound: Optional[InboundEmail] = None) -> str:
    """Turn an interpreted reply into a state change. Returns a human-readable decision."""
    prev = g.status
    g.first_reply_at = g.first_reply_at or received
    g.last_reply_at = received
    notes = []
    if it.do_not_contact and not g.do_not_contact:
        g.do_not_contact = True
        notes.append("guest asked not to be emailed again - all future emails suppressed")
        audit(s, "system", "do_not_contact", event_id=ev.id, guest_id=g.id)
    diet = [d.model_dump() for d in it.dietary]

    clear_yes = it.attendance == "ATTENDING" and not it.needs_clarification
    clear_no = it.attendance == "NOT_ATTENDING" and not it.needs_clarification
    # A details-only message ("my wife is vegetarian") from someone already attending is an update.
    update_only = (it.attendance == "NOT_STATED" and prev == GS.ATTENDING and (it.plus_ones is not None or diet)
                   and not it.contradictory and it.confidence >= settings.confidence_threshold
                   and (it.plus_ones is None or it.plus_ones <= settings.max_plus_ones))

    if clear_yes:
        if it.plus_ones is not None:
            g.plus_ones = it.plus_ones
        elif prev != GS.ATTENDING:
            g.plus_ones = 0  # said yes without mentioning anyone: just the guest
        if diet or prev != GS.ATTENDING:
            g.dietary = diet
        if prev != GS.ATTENDING:
            g.reply_order_at = received
        set_status(s, g, GS.ATTENDING, f"Replied attending, party of {g.party_size}")
        notes.insert(0, f"ATTENDING, party of {g.party_size}" + (f", dietary: {', '.join(d['label'] for d in diet)}" if diet else ""))
    elif clear_no:
        g.plus_ones, g.reply_order_at = 0, None
        set_status(s, g, GS.DECLINED, "Replied not attending")
        notes.insert(0, "DECLINED - no further RSVP emails")
    elif update_only:
        if it.plus_ones is not None:
            g.plus_ones = it.plus_ones
        if diet:
            g.dietary = diet
        set_status(s, g, GS.ATTENDING, f"Updated details, party of {g.party_size}")
        notes.insert(0, f"Update to existing RSVP: party of {g.party_size}")
    elif it.attendance == "NOT_STATED" and it.do_not_contact:
        if prev in (GS.INVITED, GS.CLARIFICATION_PENDING):
            set_status(s, g, GS.NOT_ATTENDING, "Asked not to be contacted without confirming attendance")
            notes.insert(0, "Opted out without confirming attendance - counted as not attending")
        else:
            notes.insert(0, f"Opt-out recorded; RSVP stays {prev}")
    else:
        # Unclear: one clarification email, ever.
        if g.do_not_contact:
            if prev in (GS.ATTENDING, GS.DECLINED):
                notes.insert(0, f"Unclear follow-up; cannot clarify (do-not-contact); earlier answer {prev} stands")
            else:
                set_status(s, g, GS.NOT_ATTENDING, "Unclear reply and guest asked not to be contacted")
                notes.insert(0, "Unclear + opted out - counted as not attending")
        elif not g.clarification_sent:
            subject, body = templates.clarification(ev, g)
            enqueue(s, key=f"{ev.event_code}:{g.guest_code}:{OutboundKind.CLARIFICATION}", kind=OutboundKind.CLARIFICATION,
                    to_email=g.email, subject=subject, body=body, event_id=ev.id, guest_id=g.id,
                    in_reply_to=inbound.message_id if inbound else None)
            g.clarification_sent = True
            g.reply_order_at = None
            set_status(s, g, GS.CLARIFICATION_PENDING, f"Reply was unclear ({it.reasoning[:120]}), so one clarification email was sent")
            notes.insert(0, "Unclear - the one clarification email was sent")
        elif prev in (GS.ATTENDING, GS.DECLINED):
            notes.insert(0, f"Unclear follow-up after clarification already used; earlier answer {prev} stands")
        else:
            set_status(s, g, GS.NOT_ATTENDING, "Still unclear after the clarification email")
            notes.insert(0, "Still unclear after clarification - counted as not attending")
    return "; ".join(notes)
