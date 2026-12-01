"""Final headcount report, built only from persisted guest rows."""
from __future__ import annotations

from collections import Counter
from datetime import timedelta
from typing import Any

from .models import Event, GuestStatus

REPORT_LABEL = {
    GuestStatus.CONFIRMED: "ATTENDING",
    GuestStatus.DECLINED: "DECLINED",
    GuestStatus.WAITLISTED: "WAITLISTED",
    GuestStatus.NO_REPLY: "NO_REPLY",
    GuestStatus.NOT_ATTENDING: "NOT_ATTENDING",
}


def build_report(event: Event, escalated_codes: list[str]) -> tuple[str, dict[str, Any]]:
    guests = sorted(event.guests, key=lambda g: g.guest_code)
    lines = []
    rows = []
    for g in guests:
        label = REPORT_LABEL.get(g.status, g.status)
        party = g.party_size if g.status == GuestStatus.CONFIRMED else 0
        lines.append(f"{g.guest_code} | {label} | {party}")
        rows.append({
            "guest_code": g.guest_code, "name": g.name, "is_vip": g.is_vip, "status": label, "party": party,
            "plus_ones": g.plus_ones if g.status == GuestStatus.CONFIRMED else 0,
            "requested_party": g.party_size if g.status in (GuestStatus.CONFIRMED, GuestStatus.WAITLISTED) else 0,
            "dietary": g.dietary or [], "reason": g.status_reason or "",
        })

    confirmed = [g for g in guests if g.status == GuestStatus.CONFIRMED]
    headcount = sum(g.party_size for g in confirmed)
    diet = Counter()
    for g in confirmed:
        for d in g.dietary or []:
            diet[d.get("label", "Other")] += int(d.get("count", 1))
    count = Counter(g.status for g in guests)
    totals = {
        "total_headcount": headcount,
        "attending_guests": len(confirmed),
        "additional_attendees": sum(g.plus_ones for g in confirmed),
        "declined": count[GuestStatus.DECLINED],
        "not_attending_unclear": count[GuestStatus.NOT_ATTENDING],
        "waitlisted": count[GuestStatus.WAITLISTED],
        "waitlisted_people": sum(g.party_size for g in guests if g.status == GuestStatus.WAITLISTED),
        "no_reply": count[GuestStatus.NO_REPLY],
        "invited": len(guests),
        "venue_capacity": event.venue_capacity,
        "capacity_utilisation_pct": round(100 * headcount / event.venue_capacity, 1) if event.venue_capacity else 0,
    }
    data = {"event_code": event.event_code, "event_name": event.name, "rows": rows, "totals": totals,
            "dietary": dict(sorted(diet.items())), "vip_escalations": escalated_codes}

    closed = (event.closed_at + timedelta(hours=5, minutes=30)).strftime("%d %b %Y, %I:%M %p IST") if event.closed_at else ""
    diet_lines = "\n".join(f"  {k}: {v}" for k, v in sorted(diet.items())) or "  None reported"
    esc = ", ".join(escalated_codes) if escalated_codes else "None"
    detail = "\n".join(
        f"  {g.guest_code} {g.name}: " + "; ".join(f"{d.get('label')} x{d.get('count', 1)} ({d.get('detail', '')})" for d in g.dietary)
        for g in confirmed if g.dietary
    ) or "  None"
    body = f"""Final headcount for {event.event_code} - {event.name}
RSVP window closed: {closed}

{chr(10).join(lines)}

Total headcount (incl. plus-ones): {headcount}
Attending guests: {totals['attending_guests']}
Additional attendees (plus-ones): {totals['additional_attendees']}
Declined: {totals['declined']}
Not attending (unclear after clarification / opted out): {totals['not_attending_unclear']}
Waitlisted: {totals['waitlisted']} ({totals['waitlisted_people']} people)
No reply: {totals['no_reply']}
Venue capacity: {event.venue_capacity} ({totals['capacity_utilisation_pct']}% used)

Dietary requirements (confirmed attendees only):
{diet_lines}

Dietary detail by guest:
{detail}

VIP escalations (not counted above): {esc}

This report was generated from the final saved RSVP records. Basil & Brass does not contact the caterer;
please forward the headcount yourself.
"""
    return body, data
