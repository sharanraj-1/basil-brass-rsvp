# Architecture

```
 Browser (React SPA, Vite + Tailwind)
        │  JSON over /api  (optional Bearer token)
        ▼
 FastAPI app  (backend/app/main.py) ── serves frontend/dist in production
        │
        ├── excel.py        parse + validate workbook (openpyxl, email-validator)
        ├── engine.py       state machine, reply decisions, reminders, finalisation   ◄── all business rules
        ├── allocation.py   pure seat allocation (VIP → reply order, no party split)
        ├── interpreter/    Claude structured output (messages.parse + Pydantic) → validate(); rules fallback
        ├── email/outbox.py transactional outbox: idempotency keys, claim, retry/backoff, UNKNOWN on crash
        ├── email/providers mock | SMTP send + IMAP poll
        ├── report.py       final report from persisted rows
        └── worker.py       loop: recover stuck sends → poll inbox → tick events → dispatch outbox → heartbeat
        │
        ▼
 SQLAlchemy 2 → SQLite (dev) / PostgreSQL (prod, via DATABASE_URL)
```

## Key decisions
- **One deployable.** API, worker and UI run in one container (`RUN_WORKER_IN_API=true`). The worker can also run as its own process (`python -m app.worker`); concurrent workers are safe (conditional UPDATE claims, unique idempotency keys, guarded `ACTIVE → CLOSING` transition).
- **DB as the queue** instead of Redis. Volumes are tiny (~15 events × ≤120 guests a month); a DB-backed outbox gives atomicity with business writes for free and survives restarts with no extra infrastructure. The worker derives all scheduling from state (`last_contacted_at`, `reminders_sent`, `closes_at`), so there are no in-memory timers to lose.
- **At-most-once email.** A send interrupted by a crash becomes `UNKNOWN` and is surfaced for the host to resend, rather than risking a duplicate.
- **LLM reads, code decides.** The model only fills `ReplyInterpretation`; `validate()` and `engine.apply_reply()` make every decision. The reply is passed as delimited data and the system prompt tells the model to ignore instructions inside it.
- **IMAP/SMTP** rather than Gmail API / Graph: works with Gmail, Workspace, Outlook, Zoho using an app password, no OAuth app registration needed. A Gmail-API adapter can be added behind the same two functions (`send_live`, `fetch_unseen`).
- **Time** is stored as naive UTC; the UI renders local (IST) time; emails show IST.

## Module ownership (the "eight roles")
| Area | Owner role | Files |
|---|---|---|
| Requirements, policies | Product architect | docs/PRD.md, docs/WORKFLOW.md |
| Rules, data, APIs | Backend | engine.py, allocation.py, models.py, main.py, excel.py |
| Interpretation | AI/NLP | interpreter/* , tests/test_interpreter.py |
| Email | Email/integration | email/* |
| Tests | QA | tests/* , docs/TEST_PLAN.md |
| UI | Frontend | frontend/src/* |
| Deploy, worker, health | DevOps | Dockerfile, render.yaml, worker.py, docs/DEPLOYMENT.md |
| Security | AppSec | config.py, main.py auth, upload limits, docs/DEPLOYMENT.md § Security |
