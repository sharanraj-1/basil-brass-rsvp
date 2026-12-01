# Workflow, state machine and policies

## Event lifecycle
```
upload ──validate──► (errors) ─► host sees exact errors + VALIDATION_FAILURE email to host_email; nothing created
          │
          └─ ok ─► DRAFT ──"Start RSVP"──► ACTIVE ──closes_at reached (or host "Close now")──► CLOSED
                                   (invitations queued,         (one DB transaction: resolve statuses,
                                    closes_at = start + window)   allocate seats, waitlist + escalation
                                                                   emails, report persisted + queued)
```
The window is measured from when invitations are queued ("minutes after the first email").

## Guest state machine (`engine.TRANSITIONS`)
| From | Allowed to |
|---|---|
| PENDING | INVITED |
| INVITED | ATTENDING, DECLINED, CLARIFICATION_PENDING, NOT_ATTENDING, NO_REPLY |
| ATTENDING | ATTENDING (update), DECLINED, CLARIFICATION_PENDING, CONFIRMED, WAITLISTED |
| DECLINED | ATTENDING, DECLINED, CLARIFICATION_PENDING |
| CLARIFICATION_PENDING | ATTENDING, DECLINED, NOT_ATTENDING |
| NOT_ATTENDING | ATTENDING, DECLINED, NOT_ATTENDING |
| CONFIRMED / WAITLISTED / NO_REPLY | — (final) |

Any other transition raises `InvalidTransition`. Every transition writes an audit row with the reason.

`MAYBE` from the brief is represented by `CLARIFICATION_PENDING` (the clarification has been sent).

## Reply handling (`engine.handle_inbound` → `apply_reply`)
1. **Dedupe** on Message-ID (duplicate webhooks / re-polled mail are no-ops).
2. **Bounce?** (mailer-daemon / DSN subject) → mark the referenced outbound email BOUNCED, flag guest.
3. **Match** to a guest, in order: thread headers referencing our Message-ID (sender must match the guest) → `[EVENT_ID]` in subject + sender on that event's list → sender on exactly one ACTIVE event. Otherwise UNMATCHED: stored, no state change.
4. Out-of-office auto-replies are ignored. Replies before start are stored only; after `closes_at` they are LATE.
5. Quoted history is stripped, the new text is interpreted (Claude structured output, rules fallback) and **validated** (negative/oversized plus-ones, low confidence, contradictions → needs clarification).
6. Deterministic decision:
   - clear yes → ATTENDING (plus-ones as stated, else 0); `reply_order_at` set on first yes and kept for later updates
   - clear no → DECLINED
   - details only (dietary / plus-ones) from an ATTENDING guest → update
   - opt-out only → do_not_contact; if no answer yet → NOT_ATTENDING
   - unclear → one CLARIFICATION email (if never sent and not opted out); if already used → NOT_ATTENDING (an earlier clear answer is kept instead of being overwritten by a vague follow-up)

## Reminders (`send_due_reminders`, every worker tick)
Eligible: status INVITED, not opted out, invitation actually delivered, < 2 reminders, the previous email delivered at least `reminder_gap_minutes` ago, window still open. Idempotency key `EV:G:REMINDER:n`. Opt-out is re-checked at send time, so an already-queued reminder is BLOCKED.

## Close (`finalize_event`)
INVITED → NO_REPLY; CLARIFICATION_PENDING → NOT_ATTENDING; ATTENDING → allocate → CONFIRMED / WAITLISTED (+ waitlist email); VIP NO_REPLY → escalation email (priority 10, sent before the report); report built from DB rows → EventReport + FINAL_REPORT email.

## Policies (proposed defaults — owner must approve; listed as open decisions)
| Question from the brief | Default implemented | Alternative |
|---|---|---|
| 1. Party of 3, 1 seat left | Whole party waitlisted (never split); continue down the list so a later party of 1 can take the seat ("first fit") | Strict order: stop seating at the first party that doesn't fit |
| 2. VIP party exceeds remaining seats | Same rule; VIPs are allocated first so this only happens if VIP parties alone exceed capacity, or one party is larger than the venue | Partially seat VIP / host decides |
| 3. Later correction to a yes | Latest clear answer wins while the window is open; a yes→yes update keeps the original place in line; yes→no→yes re-queues at the new time | Lock answers after first reply |
| 4. Reply after window closes | Stored as LATE, shown in Email activity; final report not changed; no auto-email | Notify host of late replies |
| 5. Conflicting dietary needs | Stored per guest as a list of `{label, count, detail}` with canonical labels; counts capped at party size; summary sums counts of CONFIRMED guests only; guest's own words kept in `detail` | Per-person dietary records |
| 6. Auto-finalise vs host confirmation | Automatic at `closes_at` (owner wants it within 2 h, hands-off); host can also close early | Host confirms before the report is sent |
| Extra | Report label `NOT_ATTENDING` for "unclear after clarification" and "opted out without answering", instead of mislabelling them DECLINED or NO_REPLY | Map them to DECLINED |
| Extra | A guest who says yes without mentioning companions is counted as party of 1 | Ask a clarification |
