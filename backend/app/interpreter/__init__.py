"""Reply interpretation service: LLM first, deterministic rules as fallback, then validation."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Optional

from ..config import settings
from .llm import LLMUnavailable, interpret_llm
from .rules import interpret_rules
from .schema import ReplyInterpretation

log = logging.getLogger("interpreter")


@dataclass
class InterpretResult:
    data: ReplyInterpretation
    interpreter: str  # "llm:<model>" | "rules" | "rules(fallback: ...)"
    validation_notes: list[str]


_QUOTE_MARKERS = [
    re.compile(r"^On [^\n]{0,200}(?:\n[^\n]{0,200}){0,2}wrote:\s*$", re.I | re.M),   # Gmail wraps long sender lines
    re.compile(r"^-{2,}\s*Original Message\s*-{2,}", re.I | re.M),
    re.compile(r"^From:\s.+$", re.M),
    re.compile(r"^_{5,}", re.M),
    re.compile(r"^Sent from my ", re.I | re.M),
]


def strip_quoted(body: str) -> str:
    """Keep only the new text of a reply: drop quoted history and signatures we can recognise."""
    text = body.replace("\r\n", "\n")
    cut = len(text)
    for rx in _QUOTE_MARKERS:
        m = rx.search(text)
        if m and m.start() < cut:
            cut = m.start()
    text = text[:cut]
    lines = [ln for ln in text.split("\n") if not ln.lstrip().startswith(">")]
    return "\n".join(lines).strip()


def validate(data: ReplyInterpretation) -> tuple[ReplyInterpretation, list[str]]:
    """Business-safe sanity checks on any interpreter output. Never invents information."""
    notes: list[str] = []
    d = data.model_copy(deep=True)
    if d.plus_ones is not None and d.plus_ones < 0:
        notes.append("negative plus_ones rejected")
        d.plus_ones = None
        d.needs_clarification = True
    if d.plus_ones is not None and d.plus_ones > settings.max_plus_ones:
        notes.append(f"plus_ones {d.plus_ones} exceeds MAX_PLUS_ONES={settings.max_plus_ones}; clarification required")
        d.needs_clarification = True
    if d.attendance == "NOT_ATTENDING" and d.plus_ones:
        notes.append("declined but plus_ones > 0: treated as contradictory")
        d.contradictory = True
    if d.contradictory:
        d.needs_clarification = True
    if d.confidence < settings.confidence_threshold:
        notes.append(f"confidence {d.confidence:.2f} below threshold {settings.confidence_threshold}")
        d.needs_clarification = True
    if d.attendance in ("UNSURE",):
        d.needs_clarification = True
    party = 1 + (d.plus_ones or 0)
    for item in d.dietary:
        if item.count > party:
            notes.append(f"dietary count for {item.label} capped at party size {party}")
            item.count = party
    return d, notes


def interpret(reply_text: str, *, guest_name: str = "", event_name: str = "", previous_state: Optional[str] = None) -> InterpretResult:
    text = reply_text.strip()
    if not text:
        empty = ReplyInterpretation(
            attendance="NOT_STATED", plus_ones=None, dietary=[], do_not_contact=False, contradictory=False,
            needs_clarification=True, reasoning="Empty reply", confidence=0.0,
        )
        return InterpretResult(empty, "rules", ["empty reply"])
    label = "rules"
    try:
        if settings.llm_available:
            raw = interpret_llm(text, guest_name=guest_name, event_name=event_name, previous_state=previous_state)
            label = f"llm:{settings.active_model}"
        else:
            raw = interpret_rules(text)
    except LLMUnavailable as exc:
        log.warning("LLM unavailable, falling back to rules: %s", exc)
        raw = interpret_rules(text)
        label = f"rules(fallback: {str(exc)[:80]})"
    data, notes = validate(raw)
    return InterpretResult(data, label, notes)
