"""Email copy. Every subject starts with the event ID in brackets, e.g. "[EV-01] ..."."""
from __future__ import annotations

from datetime import datetime, timedelta


def _ist(dt: datetime | None) -> str:
    if not dt:
        return "soon"
    return (dt + timedelta(hours=5, minutes=30)).strftime("%d %b %Y, %I:%M %p IST")


SIGNOFF = "Warm regards,\nBasil & Brass Events, Pune\n(Just reply to this email in your own words.)"


def invitation(event, guest) -> tuple[str, str]:
    subject = f"[{event.event_code}] Invitation to {event.name}"
    body = f"""Dear {guest.name},

You are warmly invited to {event.name}.

Please reply to this email by {_ist(event.closes_at)} and let us know:

  1. Will you be attending?
  2. Will you be bringing anyone? If so, how many people?
  3. Do you (or your guests) have any dietary requirements?

A short reply in your own words is perfect, for example:
"Yes, I'll be there with my wife. She is vegetarian."

{SIGNOFF}"""
    return subject, body


def reminder(event, guest, n: int) -> tuple[str, str]:
    subject = f"[{event.event_code}] Reminder: please RSVP for {event.name}"
    final = "\nThis is our final reminder.\n" if n >= 2 else ""
    body = f"""Dear {guest.name},

We haven't heard from you yet about {event.name}. Could you reply by {_ist(event.closes_at)} to let us know:

  1. Will you be attending?
  2. Will you be bringing anyone? If so, how many people?
  3. Any dietary requirements?
{final}
{SIGNOFF}"""
    return subject, body


def clarification(event, guest) -> tuple[str, str]:
    subject = f"[{event.event_code}] Please confirm your attendance"
    body = f"""Dear {guest.name},

Thank you for your response.

Could you please confirm whether you will be attending {event.name}? A simple "Yes" or "No" is enough.
Please also confirm whether you will be bringing anyone (and how many), and whether you have any dietary requirements.

If we don't receive a clear answer by {_ist(event.closes_at)}, we will not be able to hold a seat for you.

{SIGNOFF}"""
    return subject, body


def waitlist(event, guest) -> tuple[str, str]:
    party = guest.party_size
    who = "you" if party == 1 else f"your party of {party}"
    subject = f"[{event.event_code}] You are on the waitlist for {event.name}"
    body = f"""Dear {guest.name},

Thank you for confirming that you would like to attend {event.name}.

Unfortunately the venue is at full capacity and we could not reserve seats for {who}. You are on the waitlist.
The host has your details and will contact you directly if a place becomes available.

{SIGNOFF}"""
    return subject, body


def escalation(event, guest) -> tuple[str, str]:
    subject = f"[{event.event_code}] ESCALATION [{guest.guest_code}]"
    body = f"""VIP has not responded - host decision needed.

Event:   {event.event_code} - {event.name}
Guest:   {guest.guest_code} - {guest.name} ({guest.email})
Status:  NO_REPLY when the RSVP window closed ({_ist(event.closed_at or event.closes_at)})
Emails:  invitation + {guest.reminders_sent} reminder(s) sent, no reply received.

This VIP has NOT been counted in the final headcount. If you want to hold seats for them,
please contact them directly and adjust the numbers you share with the caterer.

- Basil & Brass RSVP system"""
    return subject, body


def validation_failure(event_code: str | None, filename: str, errors: list[str]) -> tuple[str, str]:
    tag = f"[{event_code}]" if event_code else "[NO-EVENT-ID]"
    subject = f"{tag} Guest list rejected - {len(errors)} problem(s) to fix"
    lines = "\n".join(f"  - {e}" for e in errors)
    body = f"""The guest list workbook "{filename}" could not be accepted, so no emails have been sent to any guest.

Please fix the following and upload the file again:

{lines}

- Basil & Brass RSVP system"""
    return subject, body
