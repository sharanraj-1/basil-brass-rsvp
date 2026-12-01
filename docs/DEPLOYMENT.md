# Deployment

## Requirements
An **always-on** process: the worker must keep running to send reminders and close windows on time. Serverless platforms that sleep (Vercel/Netlify functions, free tiers that idle) are not suitable for the worker.

## Option A — Render (blueprint included)
1. Push the `basil-brass-rsvp` folder to a Git repo.
2. Render → New → Blueprint → pick the repo. `render.yaml` creates the Docker web service + PostgreSQL.
3. Fill the secret env vars in the dashboard (see `.env.example`). Leave `EMAIL_MODE=mock` for the first deploy.
4. Open the URL, run one event end to end in simulation mode.
5. Go live (below).

## Option B — any Docker host (Railway, Fly.io, a VM)
```
docker build -t basil-brass .
docker run -p 8000:8000 --env-file backend/.env -v bbdata:/app/backend basil-brass
```
With SQLite, mount a volume for the DB file; prefer `DATABASE_URL` → PostgreSQL in production.

## Going live with email (requires explicit owner approval)
1. Create a dedicated mailbox (e.g. rsvp@basilbrass.in). For Gmail/Workspace: enable 2-Step Verification and create an App Password.
2. Set `EMAIL_FROM_ADDRESS`, `SMTP_*`, `IMAP_*` (Gmail: smtp.gmail.com:587, imap.gmail.com:993).
3. Optionally set `LIVE_RECIPIENT_ALLOWLIST=your.own@address,colleague@company.com` and run a test event with your own addresses as guests.
4. Set `EMAIL_MODE=live` and `EMAIL_LIVE_ACKNOWLEDGED=true`. `/api/health` shows `live_email_ready: true` or lists what is missing.
5. In the UI, starting an event now requires ticking "Send real emails to all N guests".
Sample/reserved addresses (`example.com`, `.test`, …) are always blocked from delivery.

## Monitoring & logging
- `GET /api/health` → `worker.alive`, `last_beat_seconds_ago`, `last_error` (inbox errors). Point an uptime monitor at it and alert if `alive` is false.
- Delivery problems (FAILED / UNKNOWN / BOUNCED / BLOCKED) are counted per event on the dashboard and listed under Email activity, with a Resend button.
- Application logs go to stdout. Credentials are never logged.

## Backups & recovery
- PostgreSQL: enable the provider's daily backups (Render does this on paid plans) + point-in-time recovery if available.
- SQLite: copy `basil_brass.db` (WAL mode — use `sqlite3 basil_brass.db ".backup backup.db"`).
- Recovery is a restart: all schedule state lives in the database. Emails interrupted mid-send become UNKNOWN and are shown for manual resend.

## Security checklist
- Set `APP_ACCESS_TOKEN` for any internet-facing deployment (the UI prompts for it). Current deployments of this demo are open by default.
- Secrets only in environment variables; `.env` is git-ignored; nothing secret reaches the browser.
- Uploads: `.xlsx` only, zip check, 5 MB limit, 2,000-row limit, read-only/data-only parsing (no macros/formulas executed).
- Guest reply text is untrusted: treated as data for the model; business rules are code.
- Simulation endpoint is disabled in live mode.
- Add per-user accounts (SSO) before more than one agency team uses it — single shared token today.
