"""Transactional outbox: enqueue inside the business transaction, dispatch from the worker.

Idempotency: every email has a deterministic idempotency_key (unique in the DB), e.g.
"EV-01:G001:REMINDER:2". Enqueuing the same key twice is a no-op, so duplicate jobs or
re-run ticks can never produce a duplicate email.

Crash safety: a row is claimed (QUEUED/RETRY -> SENDING) with a conditional UPDATE, so two workers
cannot send the same row. If a worker dies after claiming, the row is moved to UNKNOWN and is NOT
resent automatically (we cannot know whether the provider accepted it); the host can resend it.
"""
from __future__ import annotations

import logging
import uuid
from datetime import timedelta
from typing import Optional

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..audit import audit
from ..config import settings
from ..db import utcnow
from ..models import Guest, GuestStatus, OutboundEmail, OutboundKind, OutboundStatus
from . import providers

log = logging.getLogger("email.outbox")

# Escalations must reach the host before the final report.
PRIORITY = {
    OutboundKind.ESCALATION: 10,
    OutboundKind.VALIDATION_FAILURE: 20,
    OutboundKind.FINAL_REPORT: 30,
    OutboundKind.CLARIFICATION: 50,
    OutboundKind.WAITLIST: 60,
    OutboundKind.INVITATION: 100,
    OutboundKind.REMINDER: 100,
}
GUEST_KINDS = {OutboundKind.INVITATION, OutboundKind.REMINDER, OutboundKind.CLARIFICATION, OutboundKind.WAITLIST}


def new_message_id() -> str:
    sender = providers.sender_address() if settings.live_email else settings.email_from_address
    domain = sender.split("@")[-1] if sender else "basil-brass.local"
    return f"<{uuid.uuid4().hex}@{domain}>"


def enqueue(
    s: Session,
    *,
    key: str,
    kind: str,
    to_email: str,
    subject: str,
    body: str,
    event_id: Optional[int] = None,
    guest_id: Optional[int] = None,
    in_reply_to: Optional[str] = None,
) -> Optional[OutboundEmail]:
    """Insert an outbox row unless the key already exists. Returns the new row or None if duplicate."""
    if s.scalar(select(OutboundEmail.id).where(OutboundEmail.idempotency_key == key)):
        return None
    row = OutboundEmail(
        idempotency_key=key, kind=kind, to_email=to_email, subject=subject, body=body, event_id=event_id,
        guest_id=guest_id, in_reply_to=in_reply_to, message_id=new_message_id(), priority=PRIORITY.get(kind, 100),
    )
    try:
        with s.begin_nested():
            s.add(row)
            s.flush()
    except IntegrityError:  # raced with another writer on the same key
        return None
    return row


def recover_stuck(s: Session) -> int:
    cutoff = utcnow() - timedelta(seconds=settings.stuck_sending_seconds)
    rows = s.scalars(select(OutboundEmail).where(OutboundEmail.status == OutboundStatus.SENDING, OutboundEmail.claimed_at < cutoff)).all()
    for r in rows:
        r.status = OutboundStatus.UNKNOWN
        r.last_error = "Worker stopped while sending; delivery unknown. Not resent automatically to avoid duplicates."
        audit(s, "worker", "email_delivery_unknown", event_id=r.event_id, guest_id=r.guest_id, outbound_id=r.id, kind=r.kind)
    return len(rows)


def _claim(s: Session, row_id: int) -> bool:
    res = s.execute(
        update(OutboundEmail)
        .where(OutboundEmail.id == row_id, OutboundEmail.status.in_([OutboundStatus.QUEUED, OutboundStatus.RETRY]))
        .values(status=OutboundStatus.SENDING, claimed_at=utcnow(), attempts=OutboundEmail.attempts + 1)
    )
    s.commit()
    return res.rowcount == 1


def _mark_delivered(s: Session, row: OutboundEmail, status: str) -> None:
    now = utcnow()
    row.status = status
    row.sent_at = now
    row.last_error = None
    if row.guest_id:
        g = s.get(Guest, row.guest_id)
        if g:
            g.last_contacted_at = now
            if row.kind == OutboundKind.INVITATION:
                g.invitation_delivered = True


def dispatch_due(s: Session, limit: int = 50) -> int:
    """Send every due outbox row. Returns the number processed."""
    now = utcnow()
    due = s.scalars(
        select(OutboundEmail)
        .where(OutboundEmail.status.in_([OutboundStatus.QUEUED, OutboundStatus.RETRY]), or_(OutboundEmail.next_attempt_at.is_(None), OutboundEmail.next_attempt_at <= now))
        .order_by(OutboundEmail.priority, OutboundEmail.id)
        .limit(limit)
    ).all()
    done = 0
    for row_id, kind, event_id in [(r.id, r.kind, r.event_id) for r in due]:
        # The host must see escalations before the final report, even when an escalation is retrying.
        if kind == OutboundKind.FINAL_REPORT and s.scalar(select(OutboundEmail.id).where(
                OutboundEmail.event_id == event_id, OutboundEmail.kind == OutboundKind.ESCALATION,
                OutboundEmail.status.in_([OutboundStatus.QUEUED, OutboundStatus.RETRY, OutboundStatus.SENDING])).limit(1)):
            continue
        if not _claim(s, row_id):
            continue  # someone else took it
        row = s.get(OutboundEmail, row_id)
        s.refresh(row)
        guest = s.get(Guest, row.guest_id) if row.guest_id else None
        # Last-moment suppression: do-not-contact always wins, even for already-queued mail.
        if guest and guest.do_not_contact and row.kind in GUEST_KINDS:
            row.status = OutboundStatus.BLOCKED
            row.last_error = "Guest asked not to be contacted"
            s.commit()
            continue
        # A reply can land between queuing a reminder and sending it: only remind guests still awaiting a reply.
        if guest and row.kind == OutboundKind.REMINDER and guest.status != GuestStatus.INVITED:
            row.status = OutboundStatus.BLOCKED
            row.last_error = f"Guest already replied ({guest.status}); reminder not needed"
            s.commit()
            continue
        reason = providers.blocked_reason(row.to_email) if settings.live_email else None
        try:
            if reason:
                row.status = OutboundStatus.BLOCKED
                row.last_error = reason
                audit(s, "worker", "email_blocked", event_id=row.event_id, guest_id=row.guest_id, outbound_id=row.id, reason=reason)
            elif not settings.live_email:
                _mark_delivered(s, row, OutboundStatus.SIMULATED)
            else:
                problems = settings.live_email_problems()
                if problems:
                    raise providers.TransientSendError("Live email not configured: " + ", ".join(problems))
                providers.send_live(to_email=row.to_email, subject=row.subject, body=row.body, message_id=row.message_id, in_reply_to=row.in_reply_to)
                _mark_delivered(s, row, OutboundStatus.SENT)
        except providers.PermanentSendError as exc:
            row.status = OutboundStatus.FAILED
            row.last_error = str(exc)
        except providers.TransientSendError as exc:
            row.last_error = str(exc)
            if row.attempts >= settings.send_max_attempts:
                row.status = OutboundStatus.FAILED
            else:
                row.status = OutboundStatus.RETRY
                row.next_attempt_at = utcnow() + timedelta(seconds=30 * 2 ** (row.attempts - 1))
        if row.status == OutboundStatus.FAILED:
            if guest:
                guest.delivery_failed = True
            audit(s, "worker", "email_failed", event_id=row.event_id, guest_id=row.guest_id, outbound_id=row.id, error=row.last_error)
        s.commit()
        done += 1
    return done


def resend(s: Session, row: OutboundEmail) -> None:
    """Host-initiated retry of a FAILED / UNKNOWN / BOUNCED email."""
    if row.status not in {OutboundStatus.FAILED, OutboundStatus.UNKNOWN, OutboundStatus.BOUNCED}:
        raise ValueError(f"Only failed or unknown emails can be resent (status is {row.status})")
    row.status = OutboundStatus.QUEUED
    row.attempts = 0
    row.next_attempt_at = None
    row.last_error = None
