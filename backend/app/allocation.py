"""Seat allocation - pure, deterministic, no I/O.

Priority order: VIPs first, then everyone else; within each group by the time they said yes
(reply_order_at), with guest ID as the final tie-breaker so the result never depends on processing order.

A party (guest + plus-ones) is never split. A party that does not fit is waitlisted as a whole, and
allocation continues down the list, so a later, smaller party may still take the remaining seats.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Claim:
    guest_id: int
    guest_code: str
    is_vip: bool
    party_size: int
    reply_order_at: datetime


@dataclass(frozen=True)
class Decision:
    guest_id: int
    seated: bool
    reason: str


def priority_order(claims: list[Claim]) -> list[Claim]:
    return sorted(claims, key=lambda c: (0 if c.is_vip else 1, c.reply_order_at, c.guest_code))


def allocate(claims: list[Claim], capacity: int) -> list[Decision]:
    remaining = capacity
    out: list[Decision] = []
    for rank, c in enumerate(priority_order(claims), start=1):
        group = "VIP" if c.is_vip else "non-VIP"
        if c.party_size <= remaining:
            remaining -= c.party_size
            out.append(Decision(c.guest_id, True, f"Seated: priority #{rank} ({group}), party of {c.party_size}; {remaining} seat(s) left"))
        else:
            if c.party_size > capacity:
                why = f"party of {c.party_size} is larger than the venue capacity ({capacity})"
            else:
                why = f"party of {c.party_size} needs more than the {remaining} seat(s) left"
            out.append(Decision(c.guest_id, False, f"Waitlisted: priority #{rank} ({group}); {why}"))
    return out
