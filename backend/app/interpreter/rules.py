"""Deterministic keyword interpreter.

Used when no LLM is configured, or when the LLM call fails. It is deliberately conservative:
anything it cannot read confidently is marked for clarification instead of guessed.
"""
from __future__ import annotations

import re

from .schema import DietaryItem, ReplyInterpretation

NUM_WORDS = {
    "zero": 0, "no": 0, "one": 1, "a": 1, "an": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "couple": 2, "pair": 2,
}
_NUM = r"(\d+|zero|one|two|three|four|five|six|seven|eight|nine|ten)"

YES = [
    r"\byes\b", r"\byep\b", r"\byeah\b", r"\bsure\b", r"\bcount me in\b", r"\bi(?:'| a)?m in\b",
    r"\bi(?:'ll| will) (?:be )?(?:there|attend|come|join)", r"\bwill (?:be )?attend", r"\bi(?:'| a)?m coming\b",
    r"\bwe(?:'ll| will) (?:be )?(?:there|attend|come|join)", r"\bwe(?:'| a)?re coming\b", r"\bhappy to (?:attend|join|come)",
    r"\bdelighted to (?:attend|join|come)", r"\bwould love to (?:attend|join|come)", r"\bconfirm(?:ing)? (?:my|our) attendance",
    r"\baccept", r"\battending\b", r"\bsee you there\b", r"\bbring(?:ing)? my\b", r"\bwe are \w+ (?:people|of us)",
    r"\blooking forward\b", r"\bwouldn(?:'|)t miss\b", r"\bcan(?:'|no)?t wait\b", r"\bi can (?:come|make it|attend|join)\b",
    r"\b(?:will|i'll|we'll) make it\b", r"\bhaan\b", r"\bzaroor\b", r"\b(?:aaunga|aaungi|aayenge|aaenge|aa raha|aa rahi|aa rahe)\b",
]
# Only count as yes when nothing says no ("definitely not coming" is a no).
WEAK_YES = [r"\babsolutely\b", r"\bdefinitely\b", r"\bfor sure\b", r"\bof course\b", r"^\s*coming\b", r"\bjoining\b"]
NO = [
    r"\bno\b(?!\s+(?:dairy|meat|eggs?|nuts?|gluten|onion|garlic|pork|beef|seafood|fish|shellfish|requirements?|restrictions?|dietary|allergies|plus|one else|guests?))",
    r"\bcan(?:'|no)?t (?:make|attend|come|join)", r"\bcannot (?:make|attend|come|join)", r"\bunable to (?:make|attend|come|join)",
    r"\bwon(?:'|)t (?:be able|make|attend|come|be there|be joining)", r"\bnot (?:be )?(?:attending|coming|able)", r"\bdecline\b",
    r"\bregret", r"\bsorry,? (?:i|we) (?:can|won|will not|am not)", r"\bwill miss\b", r"\bout of (?:town|station)\b",
    r"\bnot going to make\b", r"\bi(?:'| a)?m out\b", r"\bnot attending\b", r"\bcount me out\b", r"\bnot this time\b",
    r"\b(?:have|need) to (?:skip|pass)\b", r"\bpass on (?:this|it)\b", r"\bwon(?:'|)t be there\b",
    r"\bnahi?n? (?:aa|aaunga|aaungi|aa paunga|aa paungi|aa sakta|aa sakti|aa payenge)\b",
]
MAYBE = [
    r"\bmaybe\b", r"\bperhaps\b", r"\bpossibly\b", r"\bnot sure\b", r"\bunsure\b", r"\bmight\b", r"\btentative",
    r"\bwill (?:let you know|confirm|check)", r"\bi(?:'ll| will) (?:let you know|confirm|check)", r"\blet me (?:check|see|confirm)",
    r"\bget back to you\b", r"\bdepends\b", r"\bnot certain\b", r"\bprobably\b", r"\bfingers crossed\b", r"\bif i can\b",
    r"\bconfirm later\b", r"\bnot yet sure\b", r"\btry (?:my best|to)\b", r"\bshayad\b",
]
DNC = [
    r"\bdon(?:'|)t (?:email|e-mail|contact|message|write to) me", r"\bdo not (?:email|e-mail|contact|message|write to) me",
    r"\bstop (?:emailing|e-mailing|contacting|messaging|sending)", r"\bunsubscribe\b", r"\bremove me\b", r"\bleave me alone\b",
    r"\bno (?:more|further) (?:emails|e-mails|messages|reminders)", r"\btake me off\b",
]
COMPANION = r"(?:wife|husband|spouse|partner|son|daughter|kid|child|friend|colleague|mother|father|mom|dad|plus[- ]?one|\+1|guest|fianc[eé]e?|boyfriend|girlfriend|brother|sister)"

DIETARY = [
    ("Vegan", r"\bvegan\b"),
    ("Jain", r"\bjain\b"),
    ("Vegetarian", r"\bvegetarian\b|\bveg\b(?!an)|\bveggie\b"),
    ("Eggless", r"\beggless\b|\bno eggs?\b|\begg allergy\b"),
    ("Pescatarian", r"\bpescatarian\b|\bpescetarian\b"),
    ("Halal", r"\bhalal\b"),
    ("Kosher", r"\bkosher\b"),
    ("Gluten-free", r"\bgluten[- ]?free\b|\bno gluten\b|\bcoeliac\b|\bceliac\b"),
    ("Dairy-free", r"\bdairy[- ]?free\b|\bno dairy\b|\blactose\b"),
    ("Nut allergy", r"\bnut[- ]?(?:allergy|free)\b|\bno nuts\b|\bpeanut\b|\ballergic to nuts\b"),
    ("Shellfish allergy", r"\bshellfish\b"),
    ("Diabetic", r"\bdiabetic\b|\bsugar[- ]?free\b"),
]


def _num(tok: str) -> int:
    return int(tok) if tok.isdigit() else NUM_WORDS.get(tok, 0)


def _any(patterns: list[str], text: str) -> bool:
    return any(re.search(p, text) for p in patterns)


def _plus_ones(text: str) -> tuple[int | None, float]:
    """Returns (plus_ones or None, confidence)."""
    if re.search(r"\b(?:just me|only me|myself only|on my own|alone|no plus[- ]?one|not bringing anyone|no one else|coming solo|solo)\b", text):
        return 0, 0.9
    m = re.search(rf"\b(?:we are|we're|we will be|we'll be|party of|total of|in all)\s+(?:a\s+)?(?:party of\s+)?{_NUM}\b", text)
    if m:
        n = _num(m.group(1))
        return (max(n - 1, 0), 0.85) if n >= 1 else (None, 0.3)
    m = re.search(rf"\b{_NUM}\s+of us\b", text)
    if m:
        n = _num(m.group(1))
        return (max(n - 1, 0), 0.85) if n >= 1 else (None, 0.3)
    m = re.search(rf"\bbring(?:ing)?\s+(?:along\s+)?{_NUM}\s+(?:\w+\s+)?(?:people|guests|others|friends|colleagues|kids|children|more)\b", text)
    if m:
        return _num(m.group(1)), 0.85
    m = re.search(rf"\bplus\s+{_NUM}\b|\+\s?(\d)\b", text)
    if m:
        tok = m.group(1) or m.group(2)
        return _num(tok), 0.8
    # Numbered groups ("2 kids") plus each named companion said to be coming ("with my wife", "my colleague will come").
    groups = sum(_num(n) for n in re.findall(rf"\b{_NUM}\s+(?:\w+\s+)?(?:kids|children|friends|colleagues|guests|people|others|family members)\b", text))
    coming = re.findall(
        rf"\b(?:with|bring(?:ing)?(?:\s+along)?|and|&|me and)\s+(?:my|our)\s+{COMPANION}\b(?!s)"
        rf"|\b(?:my|our)\s+{COMPANION}\s+(?:\w+\s+)?(?:and i\b|will\b|is coming|is joining|would\b|'ll\b|also\b)", text)
    if re.search(rf"\b(?:my|our)\s+{COMPANION}s\b", text) and not groups:
        return None, 0.5  # "my kids" with no number: ask how many
    if coming or groups:
        return len(coming) + groups, 0.85
    if re.search(rf"\b(?:my|our)\s+{COMPANION}\b", text):
        return None, 0.6  # someone is mentioned but not clearly coming: ask rather than guess
    return None, 0.0


def _why(attendance: str, contradictory: bool, plus, plus_conf: float, dnc: bool) -> str:
    """One plain sentence a host can read."""
    if contradictory:
        return "says both yes and no"
    if attendance == "UNSURE":
        return "says they are not sure yet"
    if attendance == "NOT_STATED":
        return "asked not to be emailed" if dnc else "does not say whether they are coming"
    if plus is None and plus_conf == 0.5:
        return "mentions bringing people but not how many"
    if plus is None and plus_conf == 0.6:
        return "mentions someone without saying if they are coming too"
    return "clear answer"


def interpret_rules(text: str) -> ReplyInterpretation:
    t = " " + re.sub(r"\s+", " ", text.lower().replace("’", "'")) + " "
    dnc = _any(DNC, t)
    maybe = _any(MAYBE, t)
    no = _any(NO, t)
    yes = _any(YES, t) or (_any(WEAK_YES, t) and not no)
    plus, plus_conf = _plus_ones(t)
    if plus is not None and plus > 0 and not no:
        yes = True  # "I'll bring my wife" implies attending

    diet: list[DietaryItem] = []
    if not re.search(r"\bno (?:dietary )?(?:requirements|restrictions)\b|\bnothing special\b|\beat anything\b", t):
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n", text) if s.strip()]
        for label, pat in DIETARY:
            if re.search(pat, t):
                # Quote the guest's own sentence that mentions it.
                detail = next((s for s in sentences if re.search(pat, " " + s.lower().replace("’", "'") + " ")), text.strip())
                diet.append(DietaryItem(label=label, count=1, detail=detail[:200]))

    contradictory = yes and no and not maybe
    if maybe:
        attendance, conf = "UNSURE", 0.8
    elif contradictory:
        attendance, conf = "UNSURE", 0.4
    elif yes and not no:
        attendance, conf = "ATTENDING", 0.8
    elif no and not yes:
        attendance, conf = "NOT_ATTENDING", 0.85
    else:
        attendance, conf = "NOT_STATED", 0.6

    if attendance == "ATTENDING" and 0 < plus_conf < 0.7:
        conf = min(conf, plus_conf)
    needs = attendance in {"UNSURE", "NOT_STATED"} or contradictory or conf < 0.7
    if attendance == "NOT_STATED" and dnc:
        conf, needs = 0.85, False  # a pure opt-out is clear; attendance is decided by the engine
    return ReplyInterpretation(
        attendance=attendance,  # type: ignore[arg-type]
        plus_ones=plus if attendance == "ATTENDING" or attendance == "NOT_STATED" else (0 if attendance == "NOT_ATTENDING" else plus),
        dietary=diet,
        do_not_contact=dnc,
        contradictory=contradictory,
        needs_clarification=needs,
        reasoning=_why(attendance, contradictory, plus, plus_conf, dnc),
        confidence=conf,
    )
