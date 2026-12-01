# Database schema

Defined in `backend/app/models.py` (SQLAlchemy 2). Tables are created on startup (`Base.metadata.create_all`); see "Migrations" below.

```
events 1───* guests
  │            │
  │            ├──* inbound_emails      (guest replies, raw + stripped text + AI interpretation + decision)
  │            ├──* outbound_emails     (transactional outbox; also guest-less host emails)
  │            └──1 vip_escalations     (unique per event+guest)
  ├──1 event_reports                    (final report text + JSON, one per event)
  └──* audit_logs                       (every state transition / decision)
upload_attempts                          (every validation attempt, incl. rejected files)
worker_heartbeat                         (liveness for /api/health)
```

| Table | Important columns / constraints |
|---|---|
| events | `event_code` UNIQUE; capacity, host_email, gap/window; `status` DRAFT/ACTIVE/CLOSING/CLOSED; started_at, closes_at, closed_at |
| guests | UNIQUE(event_id, guest_code), UNIQUE(event_id, email); status; plus_ones; dietary JSON `[{label,count,detail}]`; do_not_contact; reminders_sent; clarification_sent; invitation_delivered; delivery_failed; reply_order_at (allocation key); first/last_reply_at; last_contacted_at; status_reason |
| outbound_emails | `idempotency_key` UNIQUE (e.g. `EV-01:G001:REMINDER:2`), `message_id` UNIQUE (threading); kind; status QUEUED/SENDING/SENT/SIMULATED/RETRY/FAILED/BLOCKED/UNKNOWN/BOUNCED; priority; attempts; next_attempt_at; claimed_at |
| inbound_emails | `message_id` UNIQUE (dedupe); match_status MATCHED/UNMATCHED/LATE/NOT_ACTIVE/BOUNCE/IGNORED; match_method; raw_body; reply_text; interpretation JSON; interpreter; decision |
| vip_escalations | UNIQUE(event_id, guest_id) |
| event_reports | UNIQUE(event_id); body (the emailed text); data JSON (rows, totals, dietary) |
| audit_logs | actor host/system/worker/ai; action; detail JSON |

Dietary requirements are a JSON list on the guest rather than a separate table: they are always read and written with the guest, and the report aggregates them in code.

## Transactions
- Reply processing: inbound row + interpretation + state change + clarification outbox row commit together.
- Window close: status resolution, allocation, waitlist/escalation/report outbox rows, `EventReport` and `CLOSED` commit together, guarded by `UPDATE events SET status='CLOSING' WHERE status='ACTIVE'`.

## Migrations
The schema is created automatically. For production schema changes add Alembic (`alembic init`, `--autogenerate` against `app.models.Base`); not needed for the first release.

## Retention
Guest emails and reply text are personal data. Suggested policy (not automated yet): delete or anonymise guests and inbound/outbound bodies 90 days after an event closes.
