# Development log

## 2026-12-01

### Discovery
- Brief (MESA T2 mid-term PDF) and template (`BasilBrass_Input_Template.xlsx`) inspected. Template: sheets `Guests` (guest_id, name, email, vip) and `Event` (event_id, event_name, venue_capacity, host_email, reminder_gap_minutes, rsvp_window_minutes); one sample row each (EV-01, capacity 60, gap 15, window 45; G001 VIP). No hidden sheets, formulas or validation rules.
- Note: the brief's narrative says the owner *wants* the headcount sent to the caterer, but the constraints say the system never contacts the caterer. Constraint wins: report goes to the host only.
- Environment: Python 3.12, Node 24; no Docker, no PostgreSQL, no Anthropic key, no mailbox credentials.

### Decisions
- Stack: FastAPI + SQLAlchemy (SQLite dev / PostgreSQL prod) + DB-backed outbox/worker; React (Vite, TypeScript, Tailwind v4). Redis rejected as unnecessary at this volume.
- Email via SMTP + IMAP (app password) instead of Gmail API/Graph: no OAuth app registration, works across providers.
- LLM: Claude via `messages.parse` structured output into a Pydantic schema; validation + deterministic rules decide everything; keyword interpreter as fallback.
- Allocation: VIP first, then first "yes" time; parties never split; first-fit. A configurable `strict_order` option was written and then removed as speculative — recorded as an open decision instead.
- Safety: mock mode by default; live requires `EMAIL_MODE=live` + `EMAIL_LIVE_ACKNOWLEDGED=true` + per-event confirmation tick; reserved/sample domains are never delivered to.

### Completed
- Backend: workbook validation, event creation, state machine, reply matching, interpretation, reminders, clarification, allocation, waitlist, escalation, final report, outbox with retries and crash safety, audit log, API, worker.
- Frontend: dashboard, upload + validation preview, event overview, searchable guest table, reply simulator, email activity (with resend), final report (+ .txt/.csv), audit log.
- Docs: PRD, workflow/policies, architecture, schema, API, test plan, deployment, roadmap; `.env.example`, Dockerfile, render.yaml.

### Bugs found and fixed
1. Outbox rows got `next_attempt_at = wall clock`, so a test clock earlier than real time never sent them → queued rows are now due immediately (`NULL`).
2. Rules interpreter dropped "Vegetarian" whenever "Vegan" appeared in the same reply (wrong for "I'm vegetarian, she is vegan").
3. A pure "don't email me again" reply was flagged for clarification (would have sent a clarification to someone who opted out) → opt-out alone is a clear message; engine decides attendance.
4. A details-only follow-up ("my wife is vegetarian") from an attending guest could trigger a clarification → handled as an update.
5. Dietary detail quote cut mid-word in the report → now quotes the guest's full sentence.
6. Event tabs used relative links inside a splat route; React Router v7 resolved them against the full URL, breaking tab navigation → absolute links.
7. Waitlist card showed party of 1 for a party of 2 → report rows carry `requested_party`.
8. Tailwind 4.0.0 build crash → pinned 4.1.11.

### Test results
- `pytest` (at first build): **82 passed, 18 skipped** (the skipped 18 are the paid Claude eval cases; no API key). Covers all 36 required scenarios — see docs/TEST_PLAN.md.
- Frontend: `tsc -b && vite build` clean.
- Browser E2E (simulation mode, real worker, real clock):
  - Invalid sample → 3 exact errors shown, host notification queued, nothing created.
  - EV-DEMO (12 guests, capacity 10, gap 2 min, window 6 min): 12 invitations; reminders at +2 and +4 min to the 3 non-repliers only; one clarification; automatic close at +6 min; VIP G001 seated first despite replying late; G002 (last reply, party 2) waitlisted with 0 seats left; headcount 10/10; `[EV-DEMO] ESCALATION [G004]` sent before `[EV-DEMO] Final headcount`.
  - EV-QUICK (window 2 min): party of 3 waitlisted with 2 seats left, later party of 2 seated; waitlisted guest's dietary need excluded from the summary.
  - No horizontal overflow at 375 px.

### Blockers / not done
- No mailbox credentials → live SMTP/IMAP not exercised against a real server.
- No `ANTHROPIC_API_KEY` → Claude interpreter not exercised; rules interpreter in use.
- No PostgreSQL / Docker locally → not run on Postgres; image not built.
- Not deployed (needs owner approval and a host with an always-on process).

### Pending
- Owner decisions listed in docs/DEVELOPMENT_ROADMAP.md.
- Live mailbox test with allowlist; LLM eval run; deploy.

## 2026-12-01 — UI redesign (design-taste-frontend skill)
- Navigation moved to a left sidebar: wordmark, the one "New event" action, Dashboard, every event, and the open event's sections (Guests, Email activity, Final report, Audit log) as left-hand tabs. On phones: top bar with "New event" + "Menu" drawer.
- Palette "Green-black and bone" and type "General Sans" taken from the skill's direction sheet (direction "name-as-monument", seed 823032550). Its marketing-page parts (monument hero, coast photographs, scrolling name band, scroll-scaled wordmark) were not used: this is an internal tool.
- House rules applied: no tiny uppercase labels, eyebrows, monospace, outlined cards or stat-card grids; figures shown as quiet figure lines; sentence-case status chips; body text 16px in full ink.
- Gate: `lint.mjs` 0 FAIL (2 defended WARN: countdown `padStart`, em dashes as empty table cells). `inspect.mjs` at 1440/768/390 on dashboard, upload, active event, closed event, email activity, report, audit: 0 FAIL, 0 WARN except `still-page` WARN on the short upload page. Waived for the whole app: `few-pictures`, `no-footage` (no honest pictures belong in an RSVP tool).

## 2026-12-01 — Reliability pass (110-guest simulation)
- Added `tests/test_simulation.py`: 110 guests, 4 overlapping events, 20 behaviours, concurrent replies + scheduler, provider failures, independent oracle (see docs/TEST_PLAN.md).
- Bug 9 (found by the simulation): reminder queued by the scheduler was sent after the guest's decline arrived in the same minute -> dispatch now re-checks that the guest is still awaiting a reply.
- Bug 10 (found by the simulation): an escalation hit a transient failure and the final report overtook it -> the report waits while any escalation for its event is still queued or retrying (a permanently failed escalation does not hold it).
- Hardening (not testable here): inbound processing locks the event row before checking it is open, so on PostgreSQL a reply cannot interleave with the window closing. Untested on PostgreSQL.
- Result: `pytest` 87 passed, 18 skipped; simulation passes for seeds 1-3; 30 extra seeds run once: no rule violated (3 of them had no waitlist, which only trips the test's own coverage check).

## 2026-12-01 — Reply reader and UX revamp
- Reply reader (the keyword fallback used when no Claude key is set): probed with 30 real-world replies; fixed "wouldn't miss it", "can't wait to come", "count me out", "not this time", "definitely not coming", common Hinglish (haan / aaunga / nahi aa paunga), numbered groups ("my husband and 2 kids" = +3), and companions mentioned but not said to be coming ("my son is diabetic" -> asks). Reasons are now plain sentences. Eval set grew from 18 to 31 cases; all pass.
- Host can correct any answer while the window is open (`POST /api/events/{code}/guests/{guest}/answer`), keeping the guest's original reply time for seating order; audited as `answer_set_by_host`. Test added.
- Dashboard API gains `recent` (latest activity across events).
- UI rebuilt for event managers: plain-language statuses ("Coming", "Waiting for reply"); home with event cards (seats bar, coming / not coming / waiting) and a "Needs you" list for open events only; event Overview with a 4-step progress tracker, clickable numbers, latest replies showing "Understood as …" with "Please check" flags and a Fix button, VIPs and dietary-so-far; Guests with filter chips and a side panel (messages, readings, emails, Change answer); Replies; Emails sent (read in a side panel, resend); Final report; Activity log in plain words; three-step upload. Calm navy theme with a slow drifting background; reduced-motion respected.
- Checked: 101 backend tests pass; frontend builds, lint 0 errors; no sideways scrolling on any page at 390 / 768 / 1280 px; correction flow exercised in the browser.

## 2026-12-01 — Brand look
- Logo (`frontend/public/logo.svg`, also the favicon): a basil sprig rising from a brass platter on a deep-green tile with a brass edge. Wordmark "Basil & Brass" in Fraunces with a brass-gradient ampersand.
- Palette rebuilt around the brand: basil green-black ground, brass-gold gradient for primary actions and highlights, emerald for good news. Cards get a thin brass-to-basil edge light; stat tiles get a tone-tinted gradient; Home and each event open with a gradient hero band.
- Backdrop: four slowly drifting lights (basil, brass, teal, mint) over a faint moving dot grid. Logo sways gently. All motion off under reduced-motion.
- UX: closing the RSVP window uses a styled dialog that says what will happen and how many guests haven't answered (Cancel first); event alerts are links straight to the place that resolves them.
- Checked: build clean; desktop and phone screenshots; no sideways scroll at 375 px.

## 2026-12-01 — UX upgrades
- Live pop-ups: `GET /api/activity?after=<id>` feed; the app shell turns new replies, closed windows, VIP alerts and delivery failures into toasts that link to the guest or page.
- Review queue: "N replies need a quick check" banner on Overview and Replies; steps through each uncertain reply with the answer pre-filled from the reading (save or skip). A reply counts as settled once the guest replies again or the host sets the answer.
- Guest panel: previous/next (and arrow keys) through the list it was opened from, e.g. a filtered table.
- Sidebar: seat bar and countdown under every started event.
- Undo for "Change answer": `POST .../answer/undo` restores the exact previous fields within 60 s if nothing else changed for that guest; offered as an Undo button on the saved toast.
- Fix a bounced address: `POST .../guests/{guest}/email` validates, checks uniqueness, and re-queues a failed/bounced/blocked invitation to the new address.
- "For your caterer" copy-ready summary on the final report (the system still never emails the caterer).
- First-run tour (three spotlight tooltips; "Quick tour" button to replay) and light mode (toggle in the sidebar, remembered per browser).
- Tests: 104 passed (new: activity feed, undo, fix-email). Test setup now ignores a developer's local backend/.env.
- Live email test prepared in backend/.env (git-ignored, left out of the zip): still mock until a sending mailbox's app password is filled in; LIVE_RECIPIENT_ALLOWLIST limits real mail to the owner's own address.

## 2026-12-01 — Gmail via OAuth
- `EMAIL_AUTH=oauth`: "Connect Gmail" in the sidebar -> Google consent -> `/api/oauth/google/callback` (one-time state checked) -> refresh token stored in `oauth_tokens` (no password anywhere). Sending (SMTP) and reading replies (IMAP) use XOAUTH2 with short-lived access tokens refreshed automatically; Disconnect revokes and deletes the token.
- The sender address is the connected account; mail from it is ignored as our own. Token problems are retried, never dropped.
- Tests: `tests/test_oauth.py` (forged state rejected, token stored, refresh, XOAUTH2 used instead of a password, retry without an account, disconnect revokes). Full suite 109 passed. Test setup ignores local OAuth settings.
- Local backend/.env switched to live + OAuth with the allowlist locked to the owner's address; waiting for a Google Cloud OAuth client (Web application, redirect http://localhost:8040/api/oauth/google/callback).

## 2026-12-01 — Deployed (Vercel + Neon + Gmail OAuth)
- Private repo sharanraj-1/basil-brass-rsvp; Vercel project basil-brass-rsvp at https://basil-brass-rsvp-mocha.vercel.app; Neon Postgres via the Vercel marketplace.
- Serverless background work: `/api/tick` (throttled; CRON_SECRET or app auth). Ticked by the open app every 20 s, a GitHub Action every 30 min, and a daily Vercel cron. OAuth `state` is now HMAC-signed (works across serverless instances).
- Google OAuth client created in the owner's Cloud project; Gmail connected (sending from the owner's address, recipients locked by LIVE_RECIPIENT_ALLOWLIST).
- Incident: the first inbox reader took every unread email (and the first filter accepted any "[tag]" subject), so ~275 personal emails were stored and marked read during the first minutes after connecting. With the owner's approval all were marked unread again and every stored copy and audit line deleted. Fix: headers are checked first and only mail tagged with an existing event code (or a bounce) is ever downloaded; with no events the mailbox is not opened. Tests cover both.
- The sending mailbox can also be a guest: copies of our own emails (same Message-ID) are ignored; its real replies are read.
- Live test EV-LIVE1 started: invitation SENT through Gmail to the owner.
- Tests: 112 passed.

## 2026-12-01 — Gemini reply reader; live email test passed
- `LLM_PROVIDER=gemini`: Google Gemini via plain HTTPS with a JSON response schema, same validation guards and rules fallback as Claude. House rules (opt-out-only replies, self-corrections, family members mentioned without attendance, warm idioms) written into the instructions.
- Evaluation (31 replies): gemini-3.8-flash 28/31 at ~20 s each; gemini-3.5-flash-lite 27/31 before the house rules, 31/31 after, ~1.3 s each. Default model: gemini-3.5-flash-lite. Live site reports `llm:gemini-3.5-flash-lite`.
- Live email test EV-LIVE1 (real Gmail, owner as VIP guest and host, no reply): invitation, reminder 1, reminder 2, ESCALATION [G001], Final headcount, all SENT in that order.
- Tests: 113 passed.
