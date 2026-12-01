"""Database schema. See docs/DATABASE_SCHEMA.md for the relationship diagram."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, utcnow


class EventStatus:
    DRAFT = "DRAFT"  # created from a valid workbook, no email sent yet
    ACTIVE = "ACTIVE"  # invitations going out, RSVP window open
    CLOSING = "CLOSING"  # window closed, finalisation in progress (guard state)
    CLOSED = "CLOSED"  # final allocation persisted, report queued


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255))
    venue_capacity: Mapped[int] = mapped_column(Integer)
    host_email: Mapped[str] = mapped_column(String(320))
    reminder_gap_minutes: Mapped[int] = mapped_column(Integer)
    rsvp_window_minutes: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default=EventStatus.DRAFT, index=True)
    source_filename: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    upload_warnings: Mapped[list[Any]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    closes_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    guests: Mapped[list["Guest"]] = relationship(back_populates="event", cascade="all, delete-orphan", order_by="Guest.guest_code")


class GuestStatus:
    PENDING = "PENDING"  # imported, invitation not yet sent
    INVITED = "INVITED"  # invitation sent, no usable reply yet
    ATTENDING = "ATTENDING"  # said yes (provisional until allocation at window close)
    DECLINED = "DECLINED"  # said no
    CLARIFICATION_PENDING = "CLARIFICATION_PENDING"  # unclear reply; the one clarification email was sent
    NOT_ATTENDING = "NOT_ATTENDING"  # still unclear after clarification, or opted out without answering
    CONFIRMED = "CONFIRMED"  # final: seated
    WAITLISTED = "WAITLISTED"  # final: wanted to attend but did not fit
    NO_REPLY = "NO_REPLY"  # final: never replied

    OPEN = {PENDING, INVITED, ATTENDING, DECLINED, CLARIFICATION_PENDING, NOT_ATTENDING}
    FINAL = {CONFIRMED, WAITLISTED, NO_REPLY, DECLINED, NOT_ATTENDING}


class Guest(Base):
    __tablename__ = "guests"
    __table_args__ = (
        UniqueConstraint("event_id", "guest_code", name="uq_guest_code_per_event"),
        UniqueConstraint("event_id", "email", name="uq_guest_email_per_event"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), index=True)
    guest_code: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(255))
    email: Mapped[str] = mapped_column(String(320), index=True)
    is_vip: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(32), default=GuestStatus.PENDING, index=True)
    plus_ones: Mapped[int] = mapped_column(Integer, default=0)
    dietary: Mapped[list[Any]] = mapped_column(JSON, default=list)  # [{"label": "Vegetarian", "count": 1, "detail": "..."}]
    do_not_contact: Mapped[bool] = mapped_column(Boolean, default=False)
    reminders_sent: Mapped[int] = mapped_column(Integer, default=0)
    clarification_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    invitation_delivered: Mapped[bool] = mapped_column(Boolean, default=False)
    delivery_failed: Mapped[bool] = mapped_column(Boolean, default=False)
    # Ordering key for seat allocation: when the guest first said yes (kept while they stay attending).
    reply_order_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    first_reply_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_reply_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_contacted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    status_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    event: Mapped[Event] = relationship(back_populates="guests")

    @property
    def party_size(self) -> int:
        return 1 + (self.plus_ones or 0)


class OutboundKind:
    INVITATION = "INVITATION"
    REMINDER = "REMINDER"
    CLARIFICATION = "CLARIFICATION"
    WAITLIST = "WAITLIST"
    ESCALATION = "ESCALATION"
    FINAL_REPORT = "FINAL_REPORT"
    VALIDATION_FAILURE = "VALIDATION_FAILURE"


class OutboundStatus:
    QUEUED = "QUEUED"
    SENDING = "SENDING"  # claimed by a worker
    SENT = "SENT"  # accepted by the real provider
    SIMULATED = "SIMULATED"  # mock mode: recorded, NOT sent
    RETRY = "RETRY"  # transient failure, will retry
    FAILED = "FAILED"  # gave up after max attempts / permanent error
    BLOCKED = "BLOCKED"  # refused by safety rules (reserved domain, allowlist, do-not-contact)
    UNKNOWN = "UNKNOWN"  # worker died mid-send; not auto-resent to avoid duplicates
    BOUNCED = "BOUNCED"  # provider later reported non-delivery

    DELIVERED = {SENT, SIMULATED}


class OutboundEmail(Base):
    """Transactional outbox. A row is written in the same DB transaction as the decision that needs it."""

    __tablename__ = "outbound_emails"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(255), unique=True)
    event_id: Mapped[Optional[int]] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), nullable=True, index=True)
    guest_id: Mapped[Optional[int]] = mapped_column(ForeignKey("guests.id", ondelete="CASCADE"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    to_email: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(String(500))
    body: Mapped[str] = mapped_column(Text)
    message_id: Mapped[str] = mapped_column(String(320), unique=True)  # our RFC 5322 Message-ID
    in_reply_to: Mapped[Optional[str]] = mapped_column(String(320), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default=OutboundStatus.QUEUED, index=True)
    priority: Mapped[int] = mapped_column(Integer, default=100)  # lower = sent first (escalations before report)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    next_attempt_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    claimed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class InboundMatch:
    MATCHED = "MATCHED"
    UNMATCHED = "UNMATCHED"  # could not tie to a guest+event -> no state change
    LATE = "LATE"  # arrived after the RSVP window closed -> stored, no state change
    NOT_ACTIVE = "NOT_ACTIVE"  # event not started yet
    BOUNCE = "BOUNCE"  # delivery failure notice
    IGNORED = "IGNORED"  # e.g. our own mail looped back / auto-replies


class InboundEmail(Base):
    __tablename__ = "inbound_emails"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    message_id: Mapped[str] = mapped_column(String(500), unique=True)  # dedupe key
    event_id: Mapped[Optional[int]] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), nullable=True, index=True)
    guest_id: Mapped[Optional[int]] = mapped_column(ForeignKey("guests.id", ondelete="CASCADE"), nullable=True, index=True)
    from_email: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(String(500), default="")
    raw_body: Mapped[str] = mapped_column(Text, default="")
    reply_text: Mapped[str] = mapped_column(Text, default="")  # quoted history stripped
    in_reply_to: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    source: Mapped[str] = mapped_column(String(16), default="imap")  # imap | simulated | api
    match_status: Mapped[str] = mapped_column(String(16), default=InboundMatch.UNMATCHED)
    match_method: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    interpretation: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    interpreter: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    decision: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class Escalation(Base):
    __tablename__ = "vip_escalations"
    __table_args__ = (UniqueConstraint("event_id", "guest_id", name="uq_escalation_once"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), index=True)
    guest_id: Mapped[int] = mapped_column(ForeignKey("guests.id", ondelete="CASCADE"))
    reason: Mapped[str] = mapped_column(Text)
    outbound_id: Mapped[Optional[int]] = mapped_column(ForeignKey("outbound_emails.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class EventReport(Base):
    __tablename__ = "event_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), unique=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    body: Mapped[str] = mapped_column(Text)
    data: Mapped[dict[str, Any]] = mapped_column(JSON)


class UploadAttempt(Base):
    __tablename__ = "upload_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    ok: Mapped[bool] = mapped_column(Boolean)
    event_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    host_email: Mapped[Optional[str]] = mapped_column(String(320), nullable=True)
    errors: Mapped[list[Any]] = mapped_column(JSON, default=list)
    warnings: Mapped[list[Any]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_event_time", "event_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[Optional[int]] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), nullable=True)
    guest_id: Mapped[Optional[int]] = mapped_column(ForeignKey("guests.id", ondelete="CASCADE"), nullable=True)
    actor: Mapped[str] = mapped_column(String(32))  # host | system | worker | ai
    action: Mapped[str] = mapped_column(String(64))
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class OAuthToken(Base):
    """The connected sending mailbox. Only a revocable refresh token is kept, never a password."""
    __tablename__ = "oauth_tokens"

    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    email: Mapped[str] = mapped_column(String(320))
    refresh_token: Mapped[str] = mapped_column(Text)
    access_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    connected_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeat"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    last_beat_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ticks: Mapped[int] = mapped_column(Integer, default=0)
