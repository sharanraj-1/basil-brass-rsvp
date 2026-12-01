# Test plan

Run: `cd backend && .venv/Scripts/python -m pytest -q` (Windows) or `.venv/bin/python -m pytest -q`.

Tests drive the clock explicitly (`now` parameter, patched outbox clock), use a fresh SQLite file per test, mock email mode, and the deterministic interpreter.

## Required scenarios → tests
| # | Scenario | Test |
|---|---|---|
| 1 | Valid Excel upload (the supplied template itself) | test_excel::test_01_actual_template_is_valid, test_api::test_template_upload_over_http |
| 2 | Missing Guests sheet | test_excel::test_02 |
| 3 | Missing Event sheet | test_excel::test_03 |
| 4 | Empty guest list | test_excel::test_04 |
| 5 | Missing guest email | test_excel::test_05, test_05b (malformed) |
| 6 | Missing host email | test_excel::test_06 |
| 7 | Duplicate guest ID | test_excel::test_07 |
| 8 | Invalid venue capacity | test_excel::test_08 (0, -5, text, 12.5, blank) |
| 9 | Invitation sent once | test_workflow::test_09 |
| 10 | Accepts | test_10 |
| 11 | Declines | test_11 |
| 12 | Brings one | test_12 |
| 13 | Brings several | test_13 |
| 14 | Dietary | test_14 |
| 15 | Maybe → one clarification | test_15 |
| 16 | Still unclear → not attending | test_16, test_16b (no answer to clarification) |
| 17 | No further emails | test_17 |
| 18 | Reminder after configured gap | test_18_19 |
| 19 | Max two reminders | test_18_19 |
| 20 | No reminder after decline | test_20 |
| 21 | No reminder after opt-out (even if already queued) | test_21 |
| 22 | VIP priority | test_22_to_25 |
| 23 | Non-VIPs by reply time | test_22_to_25 |
| 24 | Capacity never exceeded | test_22_to_25, test_reliability::test_allocation_never_exceeds_capacity_randomised (500 random cases) |
| 25 | Waitlisted + notified | test_22_to_25 |
| 26–27 | VIP no reply → escalation (subject, body, not counted, sent before report) | test_26_27_28 |
| 28 | Window closes | test_26_27_28, test_reliability::test_33 |
| 29 | Final report format | test_29, test_dietary_counts_only_confirmed |
| 30 | Duplicate inbound email/webhook | test_reliability::test_30 |
| 31 | Duplicate job execution | test_31 (tick ×3, dispatch ×2, finalize ×2) |
| 32 | Provider outage | test_32 (retry + backoff + success), test_32b (permanent failure, reserved-domain block) |
| 33 | Restart during processing | test_33 (crash mid-send → UNKNOWN, no auto duplicate; new session resumes schedule) |
| 34 | Late reply | test_34 |
| 35 | Contradictory reply | test_35, interpreter case |
| 36 | Concurrent replies for last seat | test_36 (two threads, out-of-order processing, earlier timestamp wins) |

Additional: unmatched sender never changes state; change of mind; invalid transition rejected; all-errors-at-once validation; corrupted/non-xlsx files; oversize upload (413); auth token; simulation disabled in live mode; quoted history stripping; prompt-injection text; LLM failure → rules fallback; validation guards on AI output.

## Whole-system simulation
`tests/test_simulation.py` (3 seeds): 110 guests over 4 overlapping events, 20 scripted behaviours (yes, plus-ones, dietary, decline, maybe then yes, still unclear, contradictions, party of 12, change of mind, details-only update, opt-outs, out-of-office, silence, late reply, duplicate deliveries), VIPs, one address invited to two events, a reserved sample domain, a permanently rejected address, 20% transient provider failures, thread-matched and subject-matched replies, unknown and ambiguous senders. Replies due in the same minute and the scheduler tick run concurrently in threads. Live mode with the provider replaced by a recorder; real SMTP is patched to fail if touched.

Each guest's final status, party and dietary needs are predicted from the rules by an independent oracle in the test and compared. Then, from what the provider actually received: capacity never exceeded; at most 1 invitation / 2 reminders / 1 clarification / 1 waitlist notice per guest; no reminder after a reply or after close; reminders at least the gap apart; nothing after an opt-out; mail only to guests and the host; sample domain never handed to the provider; escalations exactly for silent VIPs and before the report; one exact final report per event (lines, totals, dietary). 30 extra seeds were also run once by hand: every rule held.

The simulation found two real defects, now fixed with deterministic regression tests: a reminder could be sent to a guest whose reply landed between queuing and sending; and a final report could reach the host before an escalation that was being retried.

## AI evaluation set
`tests/test_interpreter.py::CASES` — 18 realistic replies with expected attendance, plus-ones, dietary labels, opt-out and clarification flags. Runs against the rules interpreter always; against Claude with `ANTHROPIC_API_KEY=... RUN_LLM_EVAL=1 pytest tests/test_interpreter.py` (paid calls, ~18 requests).

## Manual / E2E
Verified in a browser against the running app: invalid upload shows exact errors and host notice; valid upload preview; create; start; simulated replies via UI and API; automatic reminders; automatic close; report screen and downloads. See DEVELOPMENT_LOG.md.

## Not yet covered
- PostgreSQL run of the suite (only SQLite was available locally). Run with `DATABASE_URL=postgresql://...` before production.
- Live SMTP/IMAP against a real mailbox (needs credentials).
- Playwright scripted E2E (manual browser run done instead).
- Load test (volumes are ~1,800 guests/month; not a concern at this scale).
