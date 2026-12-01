# PRD: Basil & Brass RSVP desk

## Problem
Basil & Brass (Pune) runs ~15 client dinners/offsites a month, 40–120 guests each. An executive emails guests, chases non-repliers, reads free-text replies and keeps a spreadsheet tally. About one event in three ends with a wrong headcount, costing ₹40,000–₹60,000 in catering over-orders each time.

## Goal
The host uploads one Excel workbook and, without anyone chasing guests, receives one reliable final headcount and dietary summary by email when the RSVP window closes (expected within 2 hours of upload).

## Users
- **Host / event executive**: uploads the list, watches progress, receives escalations and the final report.
- **Guests**: receive email only; reply in their own words.
- **Caterer**: never contacted by the system. The host forwards the headcount.

## Requirements from the brief (confirmed)
| # | Requirement | Where implemented |
|---|---|---|
| R1 | Input = .xlsx with `Guests` (guest_id, name, email, vip) and `Event` (event_id, event_name, venue_capacity, host_email, reminder_gap_minutes, rsvp_window_minutes) | `app/excel.py` |
| R2 | Invalid/incomplete file → host told clearly what is wrong, nothing sent to guests | `app/excel.py`, `/api/uploads/validate`, VALIDATION_FAILURE email |
| R3 | Every guest emailed once at start: attending? bringing anyone? dietary? | `engine.start_event`, `templates.invitation` |
| R4 | Non-repliers reminded after the event's gap, max 2 reminders | `engine.send_due_reminders` |
| R5 | Declined guests and opt-outs never emailed again | state machine + last-moment suppression in `outbox.dispatch_due` |
| R6 | Unclear reply → exactly one clarification; still unclear → not attending | `engine.apply_reply` |
| R7 | Plus-ones take seats; capacity never exceeded | `allocation.allocate` + invariant assert in `finalize_event` |
| R8 | Over capacity: VIPs first, then reply order; others told they are waitlisted | `allocation.py`, WAITLIST email |
| R9 | VIP with no reply at close: not counted, host alerted immediately, subject `ESCALATION [G004]` | `finalize_event` (escalations are dispatched before the report) |
| R10 | One final email to host, subject `Final headcount`, one `G001 \| ATTENDING \| 2` line per guest, total incl. plus-ones, count per dietary requirement | `report.py` |
| R11 | Every subject starts with `[EVENT_ID]` | `templates.py` (tested) |
| R12 | System talks to guests and host only | no caterer field or code path exists |

## Product decisions (proposed, need owner sign-off)
See `WORKFLOW.md § Policies` — party splitting, late replies, corrections, finalisation trigger, dietary representation, the extra `NOT_ATTENDING` report label.

## Out of scope
Caterer integration, SMS/WhatsApp, multi-tenant agencies, guest self-service web forms.

## Success metrics
- 0 events with headcount above capacity (enforced by code + test).
- Final report delivered at window close for 100% of events (worker heartbeat monitored on `/api/health`).
- Share of replies needing a clarification email (visible in Email activity) — target < 15% with the LLM interpreter.
