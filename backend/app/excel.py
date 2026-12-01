"""Workbook parsing and validation.

The supplied template (BasilBrass_Input_Template.xlsx) is the source of truth:
  Guests: guest_id | name | email | vip
  Event : event_id | event_name | venue_capacity | host_email | reminder_gap_minutes | rsvp_window_minutes

The whole workbook is validated before anything is created or emailed. Every problem is reported
with its sheet, row and column so the host can fix the file and upload it again.
"""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field, asdict
from typing import Any, Optional

from email_validator import EmailNotValidError, validate_email

GUEST_COLUMNS = ["guest_id", "name", "email", "vip"]
EVENT_COLUMNS = ["event_id", "event_name", "venue_capacity", "host_email", "reminder_gap_minutes", "rsvp_window_minutes"]
VIP_TRUE = {"yes", "y", "true", "1", "vip"}
VIP_FALSE = {"no", "n", "false", "0", ""}
CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]{0,63}$")


@dataclass
class Issue:
    sheet: str
    row: Optional[int]
    column: Optional[str]
    message: str

    def __str__(self) -> str:
        where = self.sheet
        if self.row:
            where += f" row {self.row}"
        if self.column:
            where += f", column '{self.column}'"
        return f"{where}: {self.message}"


@dataclass
class ParsedGuest:
    guest_code: str
    name: str
    email: str
    is_vip: bool
    row: int


@dataclass
class ParsedEvent:
    event_code: str
    name: str
    venue_capacity: int
    host_email: str
    reminder_gap_minutes: int
    rsvp_window_minutes: int


@dataclass
class ParseResult:
    ok: bool
    event: Optional[ParsedEvent] = None
    guests: list[ParsedGuest] = field(default_factory=list)
    errors: list[Issue] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)
    # Best-effort values so the host can still be emailed about a rejected file.
    event_code_hint: Optional[str] = None
    host_email_hint: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "event": asdict(self.event) if self.event else None,
            "guests": [asdict(g) for g in self.guests],
            "errors": [dict(asdict(e), text=str(e)) for e in self.errors],
            "warnings": [dict(asdict(w), text=str(w)) for w in self.warnings],
            "summary": {
                "guest_count": len(self.guests),
                "vip_count": sum(1 for g in self.guests if g.is_vip),
            },
        }


def _norm_header(v: Any) -> str:
    return str(v).strip().lower().replace(" ", "_") if v is not None else ""


def _cell_str(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _check_email(value: str) -> Optional[str]:
    """Return normalised email or None if malformed. Syntax only (no DNS lookups)."""
    try:
        res = validate_email(value, check_deliverability=False, test_environment=False)
        return res.normalized.lower()
    except EmailNotValidError:
        # example.com / .test addresses in the template are reserved but syntactically fine;
        # email_validator rejects some special-use domains, so retry permissively for those.
        try:
            res = validate_email(value, check_deliverability=False, test_environment=True)
            return res.normalized.lower()
        except EmailNotValidError:
            return None


def _positive_int(v: Any) -> Optional[int]:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool):
        return None
    try:
        f = float(str(v).strip())
    except ValueError:
        return None
    if not f.is_integer() or f <= 0:
        return None
    return int(f)


def _read_sheet(ws) -> tuple[list[str], list[tuple[int, list[Any]]]]:
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return [], []
    header = [_norm_header(h) for h in rows[0]]
    data = []
    for idx, r in enumerate(rows[1:], start=2):
        values = list(r) + [None] * (len(header) - len(r))
        if all(_cell_str(v) == "" for v in values):
            continue  # fully blank rows are ignored
        data.append((idx, values))
    return header, data


def parse_workbook(content: bytes, filename: str = "upload.xlsx", *, max_guest_rows: int = 2000) -> ParseResult:
    from openpyxl import load_workbook

    res = ParseResult(ok=False)
    errs, warns = res.errors, res.warnings

    if not filename.lower().endswith(".xlsx"):
        errs.append(Issue("File", None, None, "Only .xlsx workbooks are accepted (use the provided template)."))
        return res
    if not zipfile.is_zipfile(io.BytesIO(content)):
        errs.append(Issue("File", None, None, "The file is not a valid .xlsx workbook (it may be corrupted or renamed)."))
        return res
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:  # corrupted / unsupported
        errs.append(Issue("File", None, None, f"The workbook could not be opened: {type(exc).__name__}."))
        return res

    sheets = {ws.title.strip().lower(): ws for ws in wb.worksheets}
    guests_ws = sheets.get("guests")
    event_ws = sheets.get("event")
    if guests_ws is None:
        errs.append(Issue("Guests", None, None, "Sheet 'Guests' is missing."))
    if event_ws is None:
        errs.append(Issue("Event", None, None, "Sheet 'Event' is missing."))

    # ---------------- Event sheet ----------------
    if event_ws is not None:
        header, rows = _read_sheet(event_ws)
        missing_cols = [c for c in EVENT_COLUMNS if c not in header]
        if missing_cols:
            errs.append(Issue("Event", 1, None, f"Missing column(s): {', '.join(missing_cols)}."))
        elif not rows:
            errs.append(Issue("Event", 2, None, "The Event sheet has no event row."))
        else:
            if len(rows) > 1:
                errs.append(Issue("Event", rows[1][0], None, "The Event sheet must contain exactly one event row (one event per file)."))
            rnum, vals = rows[0]
            rec = {c: vals[header.index(c)] for c in EVENT_COLUMNS}
            code = _cell_str(rec["event_id"])
            name = _cell_str(rec["event_name"])
            host = _cell_str(rec["host_email"])
            res.event_code_hint = code or None
            if not code:
                errs.append(Issue("Event", rnum, "event_id", "Event ID is missing."))
            elif not CODE_RE.match(code):
                errs.append(Issue("Event", rnum, "event_id", f"Event ID '{code}' may only contain letters, digits, '-' and '_'."))
            if not name:
                errs.append(Issue("Event", rnum, "event_name", "Event name is missing."))
            cap = _positive_int(rec["venue_capacity"])
            if _cell_str(rec["venue_capacity"]) == "":
                errs.append(Issue("Event", rnum, "venue_capacity", "Venue capacity is missing."))
            elif cap is None:
                errs.append(Issue("Event", rnum, "venue_capacity", f"Venue capacity must be a whole number above 0 (got '{_cell_str(rec['venue_capacity'])}')."))
            host_norm = None
            if not host:
                errs.append(Issue("Event", rnum, "host_email", "Host email is missing."))
            else:
                host_norm = _check_email(host)
                if host_norm is None:
                    errs.append(Issue("Event", rnum, "host_email", f"Host email '{host}' is not a valid email address."))
                else:
                    res.host_email_hint = host_norm
            gap = _positive_int(rec["reminder_gap_minutes"])
            if gap is None:
                errs.append(Issue("Event", rnum, "reminder_gap_minutes", f"Reminder gap must be a whole number of minutes above 0 (got '{_cell_str(rec['reminder_gap_minutes'])}')."))
            window = _positive_int(rec["rsvp_window_minutes"])
            if window is None:
                errs.append(Issue("Event", rnum, "rsvp_window_minutes", f"RSVP window must be a whole number of minutes above 0 (got '{_cell_str(rec['rsvp_window_minutes'])}')."))
            if gap and window:
                if gap >= window:
                    errs.append(Issue("Event", rnum, "reminder_gap_minutes", f"Reminder gap ({gap} min) must be shorter than the RSVP window ({window} min), otherwise no reminder can ever be sent."))
                elif gap * 2 >= window:
                    warns.append(Issue("Event", rnum, "reminder_gap_minutes", f"Only one reminder fits: the second would fall at {gap * 2} min, at or after the window closes ({window} min)."))
                if window > 120:
                    warns.append(Issue("Event", rnum, "rsvp_window_minutes", f"The RSVP window is {window} min; the owner expects the final headcount within 2 hours of upload."))
            if code and name and cap and host_norm and gap and window and not any(e.sheet == "Event" for e in errs):
                res.event = ParsedEvent(code, name, cap, host_norm, gap, window)

    # ---------------- Guests sheet ----------------
    if guests_ws is not None:
        header, rows = _read_sheet(guests_ws)
        missing_cols = [c for c in GUEST_COLUMNS if c not in header]
        if missing_cols:
            errs.append(Issue("Guests", 1, None, f"Missing column(s): {', '.join(missing_cols)}."))
        elif not rows:
            errs.append(Issue("Guests", 2, None, "The guest list is empty."))
        elif len(rows) > max_guest_rows:
            errs.append(Issue("Guests", None, None, f"Too many guest rows ({len(rows)}); the limit is {max_guest_rows}."))
        else:
            seen_ids: dict[str, int] = {}
            seen_emails: dict[str, int] = {}
            for rnum, vals in rows:
                rec = {c: vals[header.index(c)] for c in GUEST_COLUMNS}
                gid = _cell_str(rec["guest_id"])
                name = _cell_str(rec["name"])
                email_raw = _cell_str(rec["email"])
                vip_raw = _cell_str(rec["vip"]).lower()
                row_ok = True
                if not gid:
                    errs.append(Issue("Guests", rnum, "guest_id", "Guest ID is missing."))
                    row_ok = False
                elif not CODE_RE.match(gid):
                    errs.append(Issue("Guests", rnum, "guest_id", f"Guest ID '{gid}' may only contain letters, digits, '-' and '_'."))
                    row_ok = False
                elif gid.upper() in seen_ids:
                    errs.append(Issue("Guests", rnum, "guest_id", f"Duplicate guest ID '{gid}' (first used on row {seen_ids[gid.upper()]})."))
                    row_ok = False
                else:
                    seen_ids[gid.upper()] = rnum
                if not name:
                    errs.append(Issue("Guests", rnum, "name", f"Guest {gid or '(no ID)'} has no name."))
                    row_ok = False
                email_norm = None
                if not email_raw:
                    errs.append(Issue("Guests", rnum, "email", f"Guest {gid or '(no ID)'} has no email address."))
                    row_ok = False
                else:
                    email_norm = _check_email(email_raw)
                    if email_norm is None:
                        errs.append(Issue("Guests", rnum, "email", f"Guest {gid or '(no ID)'} has an invalid email address '{email_raw}'."))
                        row_ok = False
                    elif email_norm in seen_emails:
                        errs.append(Issue("Guests", rnum, "email", f"Email '{email_raw}' is used by more than one guest (also row {seen_emails[email_norm]}); replies could not be matched reliably."))
                        row_ok = False
                    else:
                        seen_emails[email_norm] = rnum
                if vip_raw in VIP_TRUE:
                    is_vip = True
                elif vip_raw in VIP_FALSE:
                    is_vip = False
                    if vip_raw == "":
                        warns.append(Issue("Guests", rnum, "vip", f"VIP is blank for {gid or 'this guest'}; treated as 'No'."))
                else:
                    errs.append(Issue("Guests", rnum, "vip", f"VIP must be 'Yes' or 'No' (got '{_cell_str(rec['vip'])}')."))
                    row_ok = False
                    is_vip = False
                if row_ok and email_norm:
                    res.guests.append(ParsedGuest(gid, name, email_norm, is_vip, rnum))

            if res.event and res.event.venue_capacity and len(rows) > res.event.venue_capacity:
                warns.append(Issue("Event", None, "venue_capacity", f"{len(rows)} guests are invited for {res.event.venue_capacity} seats; some may be waitlisted."))
            if res.event and res.host_email_hint and res.host_email_hint in seen_emails:
                warns.append(Issue("Guests", seen_emails[res.host_email_hint], "email", "The host's email also appears as a guest."))
    try:
        wb.close()
    except Exception:
        pass

    res.ok = not errs and res.event is not None and bool(res.guests)
    return res
