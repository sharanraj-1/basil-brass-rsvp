# Roadmap, known limitations, open decisions

## Done (v1)
Excel validation · event creation · invitations · inbound matching · Claude/rules interpretation with validation · state machine · reminders · one clarification · plus-ones · VIP-first allocation · waitlist · VIP escalation · final report (email + UI + downloads) · transactional outbox with idempotency, retry, crash safety · audit log · dashboard and event screens · simulation mode · Docker/Render config · 82 automated tests.

## Open decisions for the owner (defaults in place, see WORKFLOW.md § Policies)
1. Party that doesn't fit the last seats: whole party waitlisted, later smaller parties may fill seats (first-fit). OK, or strict reply order?
2. Unclear-after-clarification and opt-out-without-answer shown as `NOT_ATTENDING` in the report — OK, or map to DECLINED?
3. Auto-send the final report at the deadline (current) or wait for host confirmation?
4. Late replies: stored and shown only — should the host get an email per late reply?
5. A plain "yes" counts as party of 1 — acceptable?

## Known limitations
- Live SMTP/IMAP path is implemented and unit-tested with a mocked provider, but **not yet run against a real mailbox** (no credentials).
- Claude interpreter is implemented per the current SDK but **not yet run** (no API key); the keyword interpreter is used meanwhile and is conservative (unclear → clarification).
- PostgreSQL support is configured (`psycopg`) but the suite was only run on SQLite.
- Docker image was not built locally (Docker not installed on the dev machine).
- Single shared access token, no per-user accounts or roles.
- Bounce detection relies on the bounce quoting our Message-ID; some providers' bounces will land as UNMATCHED instead (visible in the dashboard count).
- Waitlisted guests are not automatically promoted if someone declines after the close (the window is closed by then; host handles manually).
- No automated data-retention job yet.

## Next
1. Connect a real mailbox, run a private live test with an allowlist.
2. Add the API key and run `RUN_LLM_EVAL=1` eval; tune `CONFIDENCE_THRESHOLD`.
3. Deploy to Render with PostgreSQL; uptime alert on `/api/health`.
4. Alembic migrations; retention job; per-user auth.
5. Optional: Gmail API / Microsoft Graph adapters with push notifications instead of IMAP polling.
