# API

Base path `/api`. JSON unless noted. If `APP_ACCESS_TOKEN` is set, every endpoint except `/api/health` requires `Authorization: Bearer <token>` (401 otherwise). Interactive docs: `/docs` (FastAPI/OpenAPI).

| Method | Path | Purpose |
|---|---|---|
| GET | /health | Email mode, live-email readiness (missing settings), interpreter, worker heartbeat |
| GET | /dashboard | Totals across events + per-event summaries + unmatched inbound count |
| POST | /uploads/validate | multipart `file` (.xlsx). Returns `{ok, event, guests, errors[], warnings[], summary, host_notified}`. On failure queues a VALIDATION_FAILURE email to the host (if a valid host email was found). Creates nothing. |
| POST | /events | multipart `file`. Re-validates and creates a DRAFT event. 422 invalid, 409 event ID exists. |
| GET | /events | Event summaries |
| GET | /events/{code} | Event summary: counts, seats requested, headcount, pending, VIP stats, attention flags |
| POST | /events/{code}/start | `{confirm_live: bool}`. Queues invitations, opens window. 409 if already started. Live mode: 400 unless configured and `confirm_live=true`. |
| POST | /events/{code}/close | Host closes the window early (same finalisation as the deadline). |
| GET | /events/{code}/guests | Guest rows with status, party, dietary, flags, last email |
| GET | /events/{code}/emails | `{outbound[], inbound[]}` incl. bodies, statuses, interpretations, decisions |
| GET | /events/{code}/audit | Last 500 audit entries |
| GET | /events/{code}/report | Final report JSON (404 until closed) |
| GET | /events/{code}/report.txt | The emailed report as a download |
| GET | /events/{code}/report.csv | Guest-level CSV |
| POST | /events/{code}/simulate-reply | `{guest_code, body}` — **mock mode only** (403 in live). Injects a reply through the real inbound pipeline. |
| POST | /emails/{id}/resend | Re-queue a FAILED / UNKNOWN / BOUNCED email |
| GET | /inbound/unmatched | Replies that could not be tied to a guest |
| GET | /uploads | Recent upload attempts |

Error shape: `{"detail": "message"}` (or `{"detail": {"message", "errors": []}}` for 422 on create).
