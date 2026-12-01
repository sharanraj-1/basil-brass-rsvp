"""Scenarios 1-8: workbook validation."""
import pytest

from app.excel import parse_workbook

from .conftest import TEMPLATE, make_workbook


def errors(content, name="x.xlsx"):
    r = parse_workbook(content, name)
    return r, " | ".join(str(e) for e in r.errors)


@pytest.mark.skipif(not TEMPLATE.exists(), reason="supplied template not on this machine")
def test_01_actual_template_is_valid():
    r = parse_workbook(TEMPLATE.read_bytes(), TEMPLATE.name)
    assert r.ok, [str(e) for e in r.errors]
    assert r.event.event_code == "EV-01" and r.event.venue_capacity == 60
    assert r.event.reminder_gap_minutes == 15 and r.event.rsvp_window_minutes == 45
    assert [(g.guest_code, g.is_vip) for g in r.guests] == [("G001", True)]


def test_01_valid_generated_workbook():
    r, _ = errors(make_workbook())
    assert r.ok


def test_02_missing_guests_sheet():
    r, e = errors(make_workbook(sheets=("Event",)))
    assert not r.ok and "Sheet 'Guests' is missing" in e


def test_03_missing_event_sheet():
    r, e = errors(make_workbook(sheets=("Guests",)))
    assert not r.ok and "Sheet 'Event' is missing" in e


def test_04_empty_guest_list():
    r, e = errors(make_workbook(guests=[]))
    assert not r.ok and "guest list is empty" in e


def test_05_missing_guest_email():
    r, e = errors(make_workbook(guests=[("G001", "Neha", None, "No")]))
    assert not r.ok and "G001 has no email" in e


def test_05b_malformed_guest_email():
    r, e = errors(make_workbook(guests=[("G001", "Neha", "neha@@bad", "No")]))
    assert not r.ok and "invalid email" in e


def test_06_missing_host_email():
    r, e = errors(make_workbook(event=("EV-01", "Dinner", 60, None, 15, 45)))
    assert not r.ok and "Host email is missing" in e
    assert r.host_email_hint is None


def test_07_duplicate_guest_id():
    r, e = errors(make_workbook(guests=[("G001", "A", "a@mail.test", "No"), ("G001", "B", "b@mail.test", "No")]))
    assert not r.ok and "Duplicate guest ID 'G001'" in e


@pytest.mark.parametrize("cap", [0, -5, "sixty", 12.5, None])
def test_08_invalid_venue_capacity(cap):
    r, e = errors(make_workbook(event=("EV-01", "Dinner", cap, "host@example.com", 15, 45)))
    assert not r.ok and "Venue capacity" in e


def test_missing_ids_and_names():
    r, e = errors(make_workbook(guests=[(None, "A", "a@mail.test", "No"), ("G002", None, "b@mail.test", "No")],
                                event=(None, None, 60, "host@example.com", 15, 45)))
    assert "Guest ID is missing" in e and "has no name" in e and "Event ID is missing" in e and "Event name is missing" in e


@pytest.mark.parametrize("gap,window,msg", [(0, 45, "Reminder gap"), (15, 0, "RSVP window"), ("x", 45, "Reminder gap"), (45, 45, "shorter than the RSVP window")])
def test_invalid_reminder_and_window(gap, window, msg):
    r, e = errors(make_workbook(event=("EV-01", "Dinner", 60, "host@example.com", gap, window)))
    assert not r.ok and msg in e


def test_bad_vip_and_duplicate_email_and_missing_column():
    r, e = errors(make_workbook(guests=[("G001", "A", "a@mail.test", "Maybe"), ("G002", "B", "A@mail.test", "No")]))
    assert "VIP must be" in e and "used by more than one guest" in e
    r, e = errors(make_workbook(guest_header=["guest_id", "name", "vip"]))
    assert "Missing column(s): email" in e


def test_corrupted_and_wrong_format():
    r, e = errors(b"not a zip file at all", "guests.xlsx")
    assert not r.ok and "not a valid .xlsx" in e
    r, e = errors(make_workbook(), "guests.csv")
    assert not r.ok and "Only .xlsx" in e


def test_reports_all_errors_at_once():
    r = parse_workbook(make_workbook(guests=[("G001", "", "", "No"), ("G001", "B", "bad", "x")], event=("EV-01", "D", 0, "", 0, 0)), "x.xlsx")
    assert len(r.errors) >= 7


def test_warnings_do_not_block():
    r = parse_workbook(make_workbook(event=("EV-01", "Dinner", 60, "host@example.com", 30, 45)), "x.xlsx")
    assert r.ok and any("Only one reminder fits" in str(w) for w in r.warnings)
