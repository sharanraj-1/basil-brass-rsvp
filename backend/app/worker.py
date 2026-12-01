"""Background worker. Stateless: everything it needs is in the database, so a restart simply resumes.

Run standalone:  python -m app.worker
Or in-process with the API (RUN_WORKER_IN_API=true, the default for local/single-container use).
"""
from __future__ import annotations

import logging
import threading
import time

from sqlalchemy import select

from . import engine
from .config import settings
from .db import SessionLocal, init_db, utcnow
from .email import outbox, providers
from .models import WorkerHeartbeat

log = logging.getLogger("worker")


def poll_inbox(now) -> int:
    if not settings.live_email or settings.live_email_problems():
        return 0
    from .models import Event

    with SessionLocal() as s:
        codes = {c.upper() for c in s.scalars(select(Event.event_code)).all()}
    if not codes:
        return 0  # no events: nothing in the mailbox can be ours, so don't open it at all
    # At most one mailbox check a minute, across all server instances: keeps well inside Gmail's limits.
    from datetime import timedelta

    with SessionLocal() as s:
        mark = s.scalar(select(WorkerHeartbeat).where(WorkerHeartbeat.name == "inbox")) or WorkerHeartbeat(name="inbox", ticks=0)
        if mark.id and now - mark.last_beat_at < timedelta(seconds=60):
            return 0
        mark.last_beat_at, mark.ticks = now, (mark.ticks or 0) + 1
        s.add(mark)
        s.commit()
    mails = providers.fetch_unseen(codes)
    stored = []
    for m in mails:
        with SessionLocal() as s:
            try:
                engine.handle_inbound(s, m, now, source="imap")
                s.commit()
                stored.append(m.uid)  # type: ignore[attr-defined]
            except Exception:
                s.rollback()
                log.exception("failed to process inbound %s", m.message_id)
    providers.mark_seen(stored)
    return len(stored)


def run_once() -> dict:
    now = utcnow()
    stats: dict = {}
    with SessionLocal() as s:
        stats["stuck"] = outbox.recover_stuck(s)
        s.commit()
    try:
        stats["inbound"] = poll_inbox(now)
    except Exception as exc:  # provider outage: keep the rest of the loop alive
        log.warning("inbox poll failed: %s", exc)
        stats["inbound_error"] = str(exc)[:200]
    with SessionLocal() as s:
        stats.update(engine.tick(s, now))
    with SessionLocal() as s:
        stats["sent"] = outbox.dispatch_due(s)
    with SessionLocal() as s:
        hb = s.scalar(select(WorkerHeartbeat).where(WorkerHeartbeat.name == "main")) or WorkerHeartbeat(name="main", ticks=0)
        hb.last_beat_at = utcnow()
        hb.ticks = (hb.ticks or 0) + 1
        hb.last_error = stats.get("inbound_error")
        s.add(hb)
        s.commit()
    return stats


def loop(stop: threading.Event | None = None) -> None:
    log.info("worker started (interval %ss, email mode %s)", settings.worker_interval_seconds, settings.email_mode)
    while not (stop and stop.is_set()):
        try:
            run_once()
        except Exception:
            log.exception("worker tick failed")
        time.sleep(settings.worker_interval_seconds)


def start_background() -> threading.Event:
    stop = threading.Event()
    threading.Thread(target=loop, args=(stop,), daemon=True, name="rsvp-worker").start()
    return stop


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    init_db()
    loop()
