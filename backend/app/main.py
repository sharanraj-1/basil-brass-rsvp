"""HTTP API (FastAPI). Also serves the built frontend from ../frontend/dist when present."""
from __future__ import annotations

import csv
import io
import logging
import secrets
import uuid
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import engine
from .audit import audit
from .config import settings
from .db import SessionLocal, init_db, utcnow
from .email import oauth, outbox, templates
from .email.providers import IncomingMail
from .excel import parse_workbook
from .models import (
    AuditLog, Escalation, Event, EventReport, EventStatus, Guest, GuestStatus as GS, InboundEmail, InboundMatch,
    OutboundEmail, OutboundKind, OutboundStatus, UploadAttempt, WorkerHeartbeat,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    stop = None
    if settings.run_worker_in_api:
        from .worker import start_background

        stop = start_background()
    yield
    if stop:
        stop.set()


app = FastAPI(title="Basil & Brass RSVP", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def require_auth(request: Request) -> None:
    token = settings.app_access_token
    if not token:
        return
    supplied = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not secrets.compare_digest(supplied, token):
        raise HTTPException(401, "Missing or invalid access token")


Auth = Depends(require_auth)


def iso(dt):
    return dt.isoformat() + "Z" if dt else None


def get_event(s: Session, code: str) -> Event:
    ev = s.scalar(select(Event).where(Event.event_code == code))
    if not ev:
        raise HTTPException(404, f"Event {code} not found")
    return ev


def guest_json(g: Guest, last_email: Optional[OutboundEmail] = None) -> dict:
    return {
        "guest_code": g.guest_code, "name": g.name, "email": g.email, "is_vip": g.is_vip, "status": g.status,
        "plus_ones": g.plus_ones, "party_size": g.party_size, "dietary": g.dietary or [], "do_not_contact": g.do_not_contact,
        "reminders_sent": g.reminders_sent, "clarification_sent": g.clarification_sent, "delivery_failed": g.delivery_failed,
        "reply_order_at": iso(g.reply_order_at), "last_reply_at": iso(g.last_reply_at), "last_contacted_at": iso(g.last_contacted_at),
        "status_reason": g.status_reason,
        "last_email": {"kind": last_email.kind, "status": last_email.status, "at": iso(last_email.sent_at or last_email.created_at)} if last_email else None,
    }


def event_summary(s: Session, ev: Event) -> dict:
    c = Counter(g.status for g in ev.guests)
    attending = [g for g in ev.guests if g.status in (GS.ATTENDING, GS.CONFIRMED)]
    vips = [g for g in ev.guests if g.is_vip]
    failures = s.scalar(select(func.count()).select_from(OutboundEmail).where(
        OutboundEmail.event_id == ev.id, OutboundEmail.status.in_([OutboundStatus.FAILED, OutboundStatus.UNKNOWN, OutboundStatus.BOUNCED]))) or 0
    escalations = s.scalar(select(func.count()).select_from(Escalation).where(Escalation.event_id == ev.id)) or 0
    pending = c[GS.INVITED] + c[GS.CLARIFICATION_PENDING] + c[GS.PENDING]
    attention = []
    if escalations:
        attention.append(f"{escalations} VIP escalation(s)")
    if failures:
        attention.append(f"{failures} email delivery problem(s)")
    if ev.status == EventStatus.ACTIVE and c[GS.CLARIFICATION_PENDING]:
        attention.append(f"{c[GS.CLARIFICATION_PENDING]} awaiting clarification")
    requested = sum(g.party_size for g in attending)
    if ev.status == EventStatus.ACTIVE and requested > ev.venue_capacity:
        attention.append(f"Over capacity by {requested - ev.venue_capacity} (waitlist at close)")
    return {
        "event_code": ev.event_code, "name": ev.name, "status": ev.status, "venue_capacity": ev.venue_capacity,
        "host_email": ev.host_email, "reminder_gap_minutes": ev.reminder_gap_minutes, "rsvp_window_minutes": ev.rsvp_window_minutes,
        "created_at": iso(ev.created_at), "started_at": iso(ev.started_at), "closes_at": iso(ev.closes_at), "closed_at": iso(ev.closed_at),
        "upload_warnings": ev.upload_warnings or [], "source_filename": ev.source_filename,
        "counts": dict(c), "invited": len(ev.guests),
        "attending_guests": len(attending), "plus_ones": sum(g.plus_ones for g in attending), "requested_seats": requested,
        "confirmed_headcount": sum(g.party_size for g in ev.guests if g.status == GS.CONFIRMED),
        "pending": pending, "waitlisted": c[GS.WAITLISTED],
        "vip_total": len(vips), "vip_replied": sum(1 for g in vips if g.last_reply_at), "vip_attending": sum(1 for g in vips if g in attending),
        "delivery_problems": failures, "escalations": escalations, "attention": attention,
    }


# ----------------------------------------------------------------------------- system

def _live_missing() -> list[str]:
    missing = settings.live_email_problems()
    if settings.live_email and settings.email_auth == "oauth" and not oauth.account():
        missing.append("a connected Gmail account (press Connect Gmail)")
    return missing


@app.get("/api/oauth/google/start", dependencies=[Auth])
def oauth_start():
    """Returns Google's sign-in URL; the browser goes there and comes back to the callback below."""
    try:
        return {"url": oauth.start_url()}
    except oauth.OAuthError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/oauth/google/callback", include_in_schema=False)
def oauth_callback(code: str = "", state: str = "", error: str = ""):
    # Google redirects the browser here; the one-time `state` value proves the sign-in started in this app.
    from urllib.parse import quote

    if error:
        return RedirectResponse(f"/?gmail_error={quote('Google sign-in was cancelled (' + error + ').')}")
    try:
        address = oauth.finish(code, state)
    except (oauth.OAuthError, Exception) as exc:  # never show a stack trace to the browser
        return RedirectResponse(f"/?gmail_error={quote(str(exc)[:200])}")
    audit_standalone("host", "gmail_connected", email=address)
    return RedirectResponse(f"/?gmail_connected={quote(address)}")


@app.post("/api/oauth/google/disconnect", dependencies=[Auth])
def oauth_disconnect():
    address = oauth.account()
    oauth.disconnect()
    audit_standalone("host", "gmail_disconnected", email=address)
    return {"ok": True}


def audit_standalone(actor: str, action: str, **detail) -> None:
    with SessionLocal() as s:
        audit(s, actor, action, **detail)
        s.commit()


@app.api_route("/api/tick", methods=["GET", "POST"])
def tick(request: Request):
    """One round of background work (reminders, deadlines, inbox, sending) for hosts without an always-on process.
    Called by a scheduler with CRON_SECRET, or by the open app itself. Safe to call often: it is throttled, and every
    step is idempotent."""
    sent = request.headers.get("authorization", "")
    if not (settings.cron_secret and sent == f"Bearer {settings.cron_secret}"):
        require_auth(request)
    from datetime import timedelta

    from .worker import run_once

    with SessionLocal() as s:
        hb = s.scalar(select(WorkerHeartbeat).where(WorkerHeartbeat.name == "main"))
        if hb and utcnow() - hb.last_beat_at < timedelta(seconds=10):
            return {"skipped": "ran less than 10 seconds ago"}
    return run_once()


@app.get("/api/health")
def health(s: Session = Depends(db)):
    hb = s.scalar(select(WorkerHeartbeat).where(WorkerHeartbeat.name == "main"))
    age = (utcnow() - hb.last_beat_at).total_seconds() if hb else None
    return {
        "ok": True,
        "auth_required": bool(settings.app_access_token),
        "email_mode": settings.email_mode,
        "live_email_ready": settings.live_email and not _live_missing(),
        "live_email_missing": _live_missing(),
        "interpreter": f"llm:{settings.llm_model}" if settings.llm_available else "rules (no ANTHROPIC_API_KEY)",
        "email_auth": settings.email_auth,
        "oauth_configured": oauth.configured(),
        "email_account": oauth.account() if settings.email_auth == "oauth" else (settings.email_from_address or None),
        "recipient_allowlist": settings.live_recipient_allowlist,
        "worker": {"alive": age is not None and age < max(30, settings.worker_interval_seconds * 6), "last_beat_seconds_ago": age,
                   "ticks": hb.ticks if hb else 0, "last_error": hb.last_error if hb else None},
    }


@app.get("/api/dashboard", dependencies=[Auth])
def dashboard(s: Session = Depends(db)):
    events = s.scalars(select(Event).order_by(Event.created_at.desc())).all()
    summaries = [event_summary(s, e) for e in events]
    return {
        "totals": {
            "events": len(events),
            "active": sum(1 for e in events if e.status == EventStatus.ACTIVE),
            "draft": sum(1 for e in events if e.status == EventStatus.DRAFT),
            "completed": sum(1 for e in events if e.status == EventStatus.CLOSED),
            "guests": sum(x["invited"] for x in summaries),
            "confirmed": sum(x["confirmed_headcount"] for x in summaries),
            "attending_open": sum(x["requested_seats"] for x in summaries if x["status"] == EventStatus.ACTIVE),
            "pending": sum(x["pending"] for x in summaries if x["status"] == EventStatus.ACTIVE),
            "waitlisted": sum(x["waitlisted"] for x in summaries),
            "needs_attention": sum(1 for x in summaries if x["attention"]),
        },
        "events": summaries,
        "recent": [
            {"at": iso(a.created_at), "action": a.action, "event_code": code, "guest_code": gcode}
            for a, code, gcode in s.execute(
                select(AuditLog, Event.event_code, Guest.guest_code).join(Event, AuditLog.event_id == Event.id)
                .outerjoin(Guest, AuditLog.guest_id == Guest.id)
                .where(AuditLog.action.in_(["event_created", "event_started", "reply_interpreted", "reminder_queued", "vip_escalated", "event_closed", "do_not_contact", "email_failed"]))
                .order_by(AuditLog.id.desc()).limit(8)).all()
        ],
        "unmatched_inbound": s.scalar(select(func.count()).select_from(InboundEmail).where(InboundEmail.match_status == InboundMatch.UNMATCHED)) or 0,
    }


LIVE_ACTIONS = ["reply_interpreted", "event_closed", "email_failed", "vip_escalated"]


@app.get("/api/activity", dependencies=[Auth])
def activity(after: int = -1, s: Session = Depends(db)):
    """Live feed for the app's pop-ups. Without `after`, returns only the latest id to start from."""
    last = s.scalar(select(func.max(AuditLog.id))) or 0
    if after < 0:
        return {"last": last, "items": []}
    rows = s.execute(
        select(AuditLog, Event.event_code, Event.name, Guest.guest_code, Guest.name).join(Event, AuditLog.event_id == Event.id)
        .outerjoin(Guest, AuditLog.guest_id == Guest.id)
        .where(AuditLog.id > after, AuditLog.action.in_(LIVE_ACTIONS)).order_by(AuditLog.id).limit(20)).all()
    items = []
    for a, code, ev_name, gcode, gname in rows:
        r = (a.detail or {}).get("result") or {}
        items.append({"id": a.id, "action": a.action, "event_code": code, "event_name": ev_name, "guest_code": gcode, "guest_name": gname,
                      "reading": {k: r.get(k) for k in ("attendance", "plus_ones", "needs_clarification", "confidence")} | {"dietary": [d.get("label") for d in r.get("dietary") or []]} if r else None,
                      "headcount": (a.detail or {}).get("headcount")})
    return {"last": last, "items": items}


# ----------------------------------------------------------------------------- upload

async def _read_upload(file: UploadFile) -> bytes:
    content = await file.read(settings.max_upload_bytes + 1)
    if len(content) > settings.max_upload_bytes:
        raise HTTPException(413, f"File too large (limit {settings.max_upload_bytes // 1024 // 1024} MB)")
    return content


@app.post("/api/uploads/validate", dependencies=[Auth])
async def validate_upload(file: UploadFile = File(...), s: Session = Depends(db)):
    content = await _read_upload(file)
    name = Path(file.filename or "upload.xlsx").name
    res = parse_workbook(content, name, max_guest_rows=settings.max_guest_rows)
    out = res.to_dict()
    if res.ok and s.scalar(select(Event.id).where(Event.event_code == res.event.event_code)):
        out["ok"] = False
        out["errors"].append({"sheet": "Event", "row": 2, "column": "event_id", "message": f"Event ID '{res.event.event_code}' already exists.",
                              "text": f"Event row 2, column 'event_id': Event ID '{res.event.event_code}' already exists. Use a new event ID."})
    attempt = UploadAttempt(filename=name, ok=out["ok"], event_code=res.event_code_hint, host_email=res.host_email_hint,
                            errors=[e["text"] for e in out["errors"]], warnings=[w["text"] for w in out["warnings"]])
    s.add(attempt)
    s.flush()
    out["host_notified"] = False
    if not out["ok"] and res.host_email_hint:
        subject, body = templates.validation_failure(res.event_code_hint, name, attempt.errors)
        if outbox.enqueue(s, key=f"upload:{attempt.id}", kind=OutboundKind.VALIDATION_FAILURE, to_email=res.host_email_hint, subject=subject, body=body):
            out["host_notified"] = res.host_email_hint
    audit(s, "host", "upload_validated", ok=out["ok"], filename=name, errors=len(out["errors"]))
    s.commit()
    out["mode"] = settings.email_mode
    return out


@app.post("/api/events", dependencies=[Auth])
async def create_event(file: UploadFile = File(...), s: Session = Depends(db)):
    content = await _read_upload(file)
    name = Path(file.filename or "upload.xlsx").name
    res = parse_workbook(content, name, max_guest_rows=settings.max_guest_rows)
    if not res.ok:
        raise HTTPException(422, {"message": "Workbook is not valid", "errors": [str(e) for e in res.errors]})
    try:
        ev = engine.create_event(s, res, name)
        s.commit()
    except ValueError as exc:
        s.rollback()
        raise HTTPException(409, str(exc))
    return event_summary(s, ev)


# ----------------------------------------------------------------------------- events

@app.get("/api/events", dependencies=[Auth])
def list_events(s: Session = Depends(db)):
    return [event_summary(s, e) for e in s.scalars(select(Event).order_by(Event.created_at.desc())).all()]


@app.get("/api/events/{code}", dependencies=[Auth])
def get_event_detail(code: str, s: Session = Depends(db)):
    return event_summary(s, get_event(s, code))


class StartBody(BaseModel):
    confirm_live: bool = False


@app.post("/api/events/{code}/start", dependencies=[Auth])
def start(code: str, body: StartBody, s: Session = Depends(db)):
    ev = get_event(s, code)
    if settings.live_email:
        if settings.live_email_problems():
            raise HTTPException(400, "Live email is not configured: " + ", ".join(settings.live_email_problems()))
        if not body.confirm_live:
            raise HTTPException(400, "Live email mode: tick the confirmation to send real invitations to every guest.")
    try:
        n = engine.start_event(s, ev, utcnow())
        s.commit()
    except ValueError as exc:
        s.rollback()
        raise HTTPException(409, str(exc))
    return {"queued_invitations": n, "event": event_summary(s, ev)}


@app.post("/api/events/{code}/close", dependencies=[Auth])
def close_now(code: str, s: Session = Depends(db)):
    """Host closes the RSVP window early. Same finalisation as the automatic deadline."""
    ev = get_event(s, code)
    if ev.status != EventStatus.ACTIVE:
        raise HTTPException(409, f"Event is {ev.status}; only an active event can be closed.")
    audit(s, "host", "closed_early", event_id=ev.id)
    engine.finalize_event(s, ev, utcnow())
    s.commit()
    return event_summary(s, ev)


@app.get("/api/events/{code}/guests", dependencies=[Auth])
def guests(code: str, s: Session = Depends(db)):
    ev = get_event(s, code)
    last: dict[int, OutboundEmail] = {}
    for o in s.scalars(select(OutboundEmail).where(OutboundEmail.event_id == ev.id, OutboundEmail.guest_id.is_not(None)).order_by(OutboundEmail.id)).all():
        last[o.guest_id] = o
    return [guest_json(g, last.get(g.id)) for g in ev.guests]


@app.get("/api/events/{code}/emails", dependencies=[Auth])
def emails(code: str, s: Session = Depends(db)):
    ev = get_event(s, code)
    gmap = {g.id: g.guest_code for g in ev.guests}
    outbound = s.scalars(select(OutboundEmail).where(OutboundEmail.event_id == ev.id).order_by(OutboundEmail.id.desc())).all()
    inbound = s.scalars(select(InboundEmail).where(InboundEmail.event_id == ev.id).order_by(InboundEmail.id.desc())).all()
    return {
        "outbound": [{"id": o.id, "kind": o.kind, "guest_code": gmap.get(o.guest_id), "to": o.to_email, "subject": o.subject, "body": o.body,
                      "status": o.status, "attempts": o.attempts, "error": o.last_error, "created_at": iso(o.created_at), "sent_at": iso(o.sent_at)} for o in outbound],
        "inbound": [{"id": i.id, "guest_code": gmap.get(i.guest_id), "from": i.from_email, "subject": i.subject, "reply_text": i.reply_text,
                     "received_at": iso(i.received_at), "source": i.source, "match_status": i.match_status, "match_method": i.match_method,
                     "interpreter": i.interpreter, "interpretation": i.interpretation, "decision": i.decision} for i in inbound],
    }


@app.get("/api/events/{code}/audit", dependencies=[Auth])
def audit_log(code: str, s: Session = Depends(db)):
    ev = get_event(s, code)
    gmap = {g.id: g.guest_code for g in ev.guests}
    rows = s.scalars(select(AuditLog).where(AuditLog.event_id == ev.id).order_by(AuditLog.id.desc()).limit(500)).all()
    return [{"at": iso(a.created_at), "actor": a.actor, "action": a.action, "guest_code": gmap.get(a.guest_id), "detail": a.detail} for a in rows]


@app.get("/api/events/{code}/report", dependencies=[Auth])
def get_report(code: str, s: Session = Depends(db)):
    ev = get_event(s, code)
    rep = s.scalar(select(EventReport).where(EventReport.event_id == ev.id))
    if not rep:
        raise HTTPException(404, "The final report is generated when the RSVP window closes.")
    return {"generated_at": iso(rep.generated_at), "body": rep.body, **rep.data}


@app.get("/api/events/{code}/report.txt", dependencies=[Auth])
def report_txt(code: str, s: Session = Depends(db)):
    rep = get_report(code, s)
    return PlainTextResponse(rep["body"], headers={"Content-Disposition": f'attachment; filename="{code}-final-headcount.txt"'})


@app.get("/api/events/{code}/report.csv", dependencies=[Auth])
def report_csv(code: str, s: Session = Depends(db)):
    rep = get_report(code, s)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["guest_id", "name", "vip", "status", "party_size", "plus_ones", "dietary", "reason"])
    for r in rep["rows"]:
        w.writerow([r["guest_code"], r["name"], "Yes" if r["is_vip"] else "No", r["status"], r["party"], r["plus_ones"],
                    "; ".join(f"{d['label']} x{d.get('count', 1)}" for d in r["dietary"]), r["reason"]])
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{code}-final-headcount.csv"'})


# ----------------------------------------------------------------------------- simulation + email ops

class SimReply(BaseModel):
    guest_code: str
    body: str


@app.post("/api/events/{code}/simulate-reply", dependencies=[Auth])
def simulate_reply(code: str, body: SimReply, s: Session = Depends(db)):
    """Mock mode only: inject a guest reply through the same inbound pipeline a real email uses."""
    if settings.live_email:
        raise HTTPException(403, "Simulation is disabled in live email mode.")
    ev = get_event(s, code)
    g = s.scalar(select(Guest).where(Guest.event_id == ev.id, Guest.guest_code == body.guest_code))
    if not g:
        raise HTTPException(404, f"Guest {body.guest_code} not found")
    last = s.scalar(select(OutboundEmail).where(OutboundEmail.guest_id == g.id).order_by(OutboundEmail.id.desc()))
    mail = IncomingMail(message_id=f"<sim-{uuid.uuid4().hex}@simulated.local>", from_email=g.email,
                        subject=f"Re: {last.subject}" if last else f"[{ev.event_code}] RSVP", body=body.body,
                        in_reply_to=last.message_id if last else "", received_at=utcnow())
    rec = engine.handle_inbound(s, mail, utcnow(), source="simulated")
    s.commit()
    return {"match_status": rec.match_status, "interpreter": rec.interpreter, "interpretation": rec.interpretation,
            "decision": rec.decision, "guest": guest_json(g)}


class HostAnswer(BaseModel):
    attending: bool
    plus_ones: int = 0
    dietary: list[str] = []


@app.post("/api/events/{code}/guests/{guest_code}/answer", dependencies=[Auth])
def set_answer(code: str, guest_code: str, body: HostAnswer, s: Session = Depends(db)):
    """The host records or corrects a guest's answer (e.g. the reply was misread, or the guest phoned)."""
    from .interpreter.schema import CANONICAL_DIETARY, DietaryItem, ReplyInterpretation

    ev = get_event(s, code)
    if ev.status != EventStatus.ACTIVE:
        raise HTTPException(409, "Answers can only be changed while the RSVP window is open.")
    g = s.scalar(select(Guest).where(Guest.event_id == ev.id, Guest.guest_code == guest_code))
    if not g:
        raise HTTPException(404, f"Guest {guest_code} not found")
    if not 0 <= body.plus_ones <= settings.max_plus_ones:
        raise HTTPException(422, f"Extra guests must be between 0 and {settings.max_plus_ones}.")
    bad = [d for d in body.dietary if d not in CANONICAL_DIETARY]
    if bad:
        raise HTTPException(422, f"Unknown dietary option(s): {', '.join(bad)}")
    diet = [DietaryItem(label=d, count=1, detail="Set by host") for d in body.dietary] if body.attending else []
    it = ReplyInterpretation(attendance="ATTENDING" if body.attending else "NOT_ATTENDING", plus_ones=body.plus_ones if body.attending else 0,
                             dietary=diet, do_not_contact=False, contradictory=False, needs_clarification=False,
                             reasoning="Set by host", confidence=1.0)
    before = _snapshot(g)
    # Keep the guest's place in the queue: their own reply time, not the time of the correction.
    decision = engine.apply_reply(s, ev, g, it, g.last_reply_at or utcnow())
    g.dietary = [d.model_dump() for d in diet]
    g.status_reason = f"Set by you: {'coming, party of ' + str(g.party_size) if body.attending else 'not coming'}"
    audit(s, "host", "answer_set_by_host", event_id=ev.id, guest_id=g.id, guest=g.guest_code, attending=body.attending,
          plus_ones=it.plus_ones, dietary=body.dietary, before=before)
    s.commit()
    return {"decision": decision, "guest": guest_json(g)}


UNDO_FIELDS = ("status", "status_reason", "plus_ones", "dietary", "reply_order_at", "first_reply_at", "last_reply_at")
UNDO_SECONDS = 60


def _snapshot(g: Guest) -> dict:
    return {f: (v.isoformat() if hasattr(v, "isoformat") else v) for f in UNDO_FIELDS for v in [getattr(g, f)]}


@app.post("/api/events/{code}/guests/{guest_code}/answer/undo", dependencies=[Auth])
def undo_answer(code: str, guest_code: str, s: Session = Depends(db)):
    """Put a guest back exactly as they were before the host's last change, if nothing else has happened since."""
    from datetime import datetime, timedelta

    ev = get_event(s, code)
    g = s.scalar(select(Guest).where(Guest.event_id == ev.id, Guest.guest_code == guest_code))
    if not g:
        raise HTTPException(404, f"Guest {guest_code} not found")
    last = s.scalar(select(AuditLog).where(AuditLog.guest_id == g.id, AuditLog.action != "state_transition").order_by(AuditLog.id.desc()))
    if ev.status != EventStatus.ACTIVE or not last or last.action != "answer_set_by_host" or "before" not in last.detail:
        raise HTTPException(409, "Nothing to undo: the guest has changed since, or the RSVP window has closed.")
    if utcnow() - last.created_at > timedelta(seconds=UNDO_SECONDS):
        raise HTTPException(409, "Too late to undo. Use Change answer instead.")
    for f, v in last.detail["before"].items():
        setattr(g, f, datetime.fromisoformat(v) if f.endswith("_at") and v else v)
    audit(s, "host", "answer_undone", event_id=ev.id, guest_id=g.id, guest=g.guest_code, restored=last.detail["before"]["status"])
    s.commit()
    return {"guest": guest_json(g)}


class NewEmail(BaseModel):
    email: str


@app.post("/api/events/{code}/guests/{guest_code}/email", dependencies=[Auth])
def change_email(code: str, guest_code: str, body: NewEmail, s: Session = Depends(db)):
    """Correct a guest's address (e.g. after a bounce) and send their invitation again to the new one."""
    from .excel import _check_email

    ev = get_event(s, code)
    if ev.status not in (EventStatus.DRAFT, EventStatus.ACTIVE):
        raise HTTPException(409, "Addresses can only be changed before the RSVP window closes.")
    g = s.scalar(select(Guest).where(Guest.event_id == ev.id, Guest.guest_code == guest_code))
    if not g:
        raise HTTPException(404, f"Guest {guest_code} not found")
    new = _check_email(body.email.strip())
    if not new:
        raise HTTPException(422, f"'{body.email}' is not a valid email address.")
    if s.scalar(select(Guest.id).where(Guest.event_id == ev.id, Guest.email == new, Guest.id != g.id)):
        raise HTTPException(409, "Another guest on this list already uses that address.")
    old, g.email, g.delivery_failed = g.email, new, False
    resent = False
    inv = s.scalar(select(OutboundEmail).where(OutboundEmail.guest_id == g.id, OutboundEmail.kind == OutboundKind.INVITATION))
    if inv and not g.do_not_contact and inv.status in (OutboundStatus.FAILED, OutboundStatus.BOUNCED, OutboundStatus.UNKNOWN, OutboundStatus.BLOCKED):
        inv.to_email, inv.status, inv.attempts, inv.next_attempt_at, inv.last_error = new, OutboundStatus.QUEUED, 0, None, None
        resent = True
    elif inv and inv.status in (OutboundStatus.QUEUED, OutboundStatus.RETRY):
        inv.to_email = new  # not sent yet: it simply goes to the new address
    audit(s, "host", "email_changed", event_id=ev.id, guest_id=g.id, guest=g.guest_code, old=old, new=new, invitation_resent=resent)
    s.commit()
    return {"resent": resent, "guest": guest_json(g)}


@app.post("/api/emails/{email_id}/resend", dependencies=[Auth])
def resend(email_id: int, s: Session = Depends(db)):
    row = s.get(OutboundEmail, email_id)
    if not row:
        raise HTTPException(404, "Email not found")
    try:
        outbox.resend(s, row)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    audit(s, "host", "email_resend", event_id=row.event_id, guest_id=row.guest_id, outbound_id=row.id)
    s.commit()
    return {"status": row.status}


@app.get("/api/inbound/unmatched", dependencies=[Auth])
def unmatched(s: Session = Depends(db)):
    rows = s.scalars(select(InboundEmail).where(InboundEmail.match_status == InboundMatch.UNMATCHED).order_by(InboundEmail.id.desc()).limit(200)).all()
    return [{"id": r.id, "from": r.from_email, "subject": r.subject, "reply_text": r.reply_text, "received_at": iso(r.received_at), "decision": r.decision} for r in rows]


@app.get("/api/uploads", dependencies=[Auth])
def uploads(s: Session = Depends(db)):
    rows = s.scalars(select(UploadAttempt).order_by(UploadAttempt.id.desc()).limit(50)).all()
    return [{"id": r.id, "filename": r.filename, "ok": r.ok, "event_code": r.event_code, "errors": r.errors, "at": iso(r.created_at)} for r in rows]


# ----------------------------------------------------------------------------- frontend

DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        f = (DIST / path).resolve()
        ok = path and f.is_file() and DIST.resolve() in f.parents
        return FileResponse(f if ok else DIST / "index.html")
