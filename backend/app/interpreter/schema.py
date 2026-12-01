"""Production schema for an interpreted guest reply.

The interpreter only describes what the guest SAID. It never decides seating, waitlisting or
whether to send email - that is deterministic backend logic in app/engine.py.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

Attendance = Literal["ATTENDING", "NOT_ATTENDING", "UNSURE", "NOT_STATED"]

CANONICAL_DIETARY = [
    "Vegetarian",
    "Vegan",
    "Jain",
    "Eggless",
    "Pescatarian",
    "Halal",
    "Kosher",
    "Gluten-free",
    "Dairy-free",
    "Nut allergy",
    "Shellfish allergy",
    "Diabetic",
    "Other",
]


class DietaryItem(BaseModel):
    label: str = Field(description="One of the canonical labels: " + ", ".join(CANONICAL_DIETARY))
    count: int = Field(description="How many people in the party this applies to (>=1)")
    detail: str = Field(description="The guest's own words for this requirement, e.g. 'no dairy please'")

    @field_validator("label")
    @classmethod
    def _canon(cls, v: str) -> str:
        for c in CANONICAL_DIETARY:
            if v.strip().lower() == c.lower():
                return c
        return "Other"

    @field_validator("count")
    @classmethod
    def _count(cls, v: int) -> int:
        return max(1, int(v))


class ReplyInterpretation(BaseModel):
    attendance: Attendance = Field(
        description="ATTENDING = clearly coming; NOT_ATTENDING = clearly not coming; UNSURE = maybe/not sure/will confirm later; NOT_STATED = reply does not say"
    )
    plus_ones: Optional[int] = Field(
        description="Number of ADDITIONAL people the guest is bringing (not counting the guest). null if not mentioned. 'my wife' = 1, 'we are three' = 2."
    )
    dietary: list[DietaryItem] = Field(description="Dietary requirements mentioned; empty list if none or 'no requirements'")
    do_not_contact: bool = Field(description="True only if the guest asks not to be emailed again / to be removed / left alone")
    contradictory: bool = Field(description="True if the reply contains conflicting statements (e.g. 'yes I'll come' and 'I can't make it')")
    needs_clarification: bool = Field(description="True if attendance or party size cannot be determined with confidence")
    reasoning: str = Field(description="One short sentence explaining the reading of the reply")
    confidence: float = Field(description="0.0-1.0 confidence in this reading")

    @field_validator("confidence")
    @classmethod
    def _clamp(cls, v: float) -> float:
        return max(0.0, min(1.0, float(v)))

    @field_validator("plus_ones")
    @classmethod
    def _plus(cls, v: Optional[int]) -> Optional[int]:
        if v is None:
            return None
        return int(v)
