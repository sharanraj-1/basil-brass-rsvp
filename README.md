# Basil & Brass — RSVP desk

Upload one guest-list workbook; the system invites every guest by email, chases non-repliers (max two reminders), reads free-text replies, asks one clarifying question when a reply is unclear, seats VIPs first and everyone else in reply order without exceeding the venue, waitlists the rest, escalates silent VIPs to the host and emails the host one final headcount + dietary summary when the RSVP window closes. It never contacts the caterer.

## Run locally (Windows / PowerShell)
Prerequisites: Python 3.12, Node 20+.

```powershell
cd basil-brass-rsvp\backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
cd ..\frontend
npm install
npm run build
cd ..\backend
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```
Open http://localhost:8000. Defaults: simulation email mode, SQLite file `backend/basil_brass.db`, scheduler running inside the API process, keyword interpreter (add `ANTHROPIC_API_KEY` to use Claude).

Frontend hot-reload during development: run the API on port 8000 as above and `npm run dev` in `frontend` (http://localhost:5173, proxies `/api`).

## Try it
1. **New event** → use the "12-guest demo" sample file (capacity 10, reminder every 2 min, 6-minute window) → **Create event** → **Start RSVP**.
2. In simulation mode a **Guest reply** panel appears on the event page; type replies such as "I'll bring my wife, she is vegetarian" or "maybe".
3. Watch reminders go out automatically, then the window close: waitlist notices, `[EV-DEMO] ESCALATION [G004]`, and `[EV-DEMO] Final headcount` appear under **Email activity**; the **Final report** tab shows the same numbers with .txt/.csv downloads.
4. Try the "invalid file" sample to see validation errors and the host notification.

## Tests
```powershell
cd backend
.venv\Scripts\python -m pytest -q
```
87 tests cover all 36 required scenarios plus a 110-guest, 4-event simulation (see docs/TEST_PLAN.md). The 18-case Claude evaluation runs only with `ANTHROPIC_API_KEY` and `RUN_LLM_EVAL=1`.

## Configuration
All settings are environment variables — see `.env.example`. Nothing secret is in the code.

| What | Needed for | Status |
|---|---|---|
| `ANTHROPIC_API_KEY` | Claude reading replies (otherwise keyword rules) | not provided |
| `SMTP_*`, `IMAP_*`, `EMAIL_FROM_ADDRESS` | real email | not provided |
| `EMAIL_MODE=live` + `EMAIL_LIVE_ACKNOWLEDGED=true` | deliberate switch to send real email | off |
| `DATABASE_URL` (PostgreSQL) | production database | optional; SQLite by default |
| `APP_ACCESS_TOKEN` | protecting a public deployment | optional |

## Docs
- [PRD](docs/PRD.md) · [Workflow, state machine & policies](docs/WORKFLOW.md) · [Architecture](docs/ARCHITECTURE.md)
- [Database schema](docs/DATABASE_SCHEMA.md) · [API](docs/API_SPECIFICATION.md) · [Test plan](docs/TEST_PLAN.md)
- [Deployment](docs/DEPLOYMENT.md) · [Roadmap & known limitations](docs/DEVELOPMENT_ROADMAP.md) · [Development log](DEVELOPMENT_LOG.md)
