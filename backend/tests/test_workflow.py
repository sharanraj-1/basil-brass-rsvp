"""Scenarios 9-29, 34, 35: the RSVP lifecycle with a driven clock."""
from datetime import timedelta

from sqlalchemy import select

from app import engine
from app.models import Escalation, EventReport, EventStatus, GuestStatus as GS, InboundMatch, OutboundKind, OutboundStatus

from .conftest import T0, deliver, guests_n, outbound, reply, run_until

M = lambda n: timedelta(minutes=n)  # noqa: E731


def test_09_initial_invitation_sent_once(session, make_event):
    ev = make_event()
    inv = outbound(session, kind=OutboundKind.INVITATION)
    assert len(inv) == 5 and all(o.status == OutboundStatus.SIMULATED for o in inv)
    assert all(o.subject == "[EV-01] Invitation to Annual Client Dinner" for o in inv)
    assert "attending" in inv[0].body and "bringing anyone" in inv[0].body and "dietary" in inv[0].body
    try:
        engine.start_event(session, ev, T0 + M(1))
        raise AssertionError("second start must fail")
    except ValueError:
        session.rollback()
    assert len(outbound(session, kind=OutboundKind.INVITATION)) == 5


def test_10_guest_accepts(session, make_event):
    ev = make_event()
    _, g = reply(session, ev, "G001", "Yes, I'll be attending.", T0 + M(3))
    assert g.status == GS.ATTENDING and g.plus_ones == 0 and g.reply_order_at == T0 + M(3)


def test_11_guest_declines(session, make_event):
    ev = make_event()
    _, g = reply(session, ev, "G001", "Sorry, I cannot attend.", T0 + M(3))
    assert g.status == GS.DECLINED and g.party_size == 1


def test_12_brings_one(session, make_event):
    ev = make_event()
    _, g = reply(session, ev, "G001", "I'll bring my wife.", T0 + M(3))
    assert g.status == GS.ATTENDING and g.plus_ones == 1 and g.party_size == 2


def test_13_brings_multiple(session, make_event):
    ev = make_event()
    _, g = reply(session, ev, "G001", "We are three people, see you there!", T0 + M(3))
    assert g.status == GS.ATTENDING and g.plus_ones == 2
    _, g2 = reply(session, ev, "G002", "Yes, I'm coming and bringing two colleagues.", T0 + M(4))
    assert g2.plus_ones == 2


def test_14_dietary(session, make_event):
    ev = make_event()
    _, g = reply(session, ev, "G001", "Yes, I'll be there. I am vegetarian. No dairy, please.", T0 + M(3))
    assert g.status == GS.ATTENDING
    assert {d["label"] for d in g.dietary} == {"Vegetarian", "Dairy-free"}


def test_15_maybe_gets_one_clarification(session, make_event):
    ev = make_event()
    rec, g = reply(session, ev, "G001", "Maybe, I'll confirm.", T0 + M(3))
    assert g.status == GS.CLARIFICATION_PENDING and g.clarification_sent
    clar = outbound(session, kind=OutboundKind.CLARIFICATION)
    assert len(clar) == 1 and clar[0].subject == "[EV-01] Please confirm your attendance"
    _, g = reply(session, ev, "G001", "Yes, I'll be there.", T0 + M(5))
    assert g.status == GS.ATTENDING


def test_16_still_unclear_after_clarification(session, make_event):
    ev = make_event()
    reply(session, ev, "G001", "I am not sure yet.", T0 + M(3))
    _, g = reply(session, ev, "G001", "Possibly, depends on my schedule.", T0 + M(6))
    assert g.status == GS.NOT_ATTENDING
    assert len(outbound(session, kind=OutboundKind.CLARIFICATION)) == 1  # never a second clarification


def test_16b_no_answer_to_clarification_counts_not_attending(session, make_event):
    ev = make_event()
    reply(session, ev, "G001", "maybe", T0 + M(3))
    run_until(session, ev, T0 + M(45))
    g = next(x for x in ev.guests if x.guest_code == "G001")
    assert g.status == GS.NOT_ATTENDING


def test_17_do_not_contact(session, make_event):
    ev = make_event()
    _, g = reply(session, ev, "G001", "Please don't email me again.", T0 + M(3))
    assert g.do_not_contact and g.status == GS.NOT_ATTENDING
    run_until(session, ev, T0 + M(46))
    assert not outbound(session, guest_id=g.id, kind=OutboundKind.REMINDER)


def test_18_19_reminders_at_gap_max_two(session, make_event):
    ev = make_event(guests=guests_n(1), gap=10, window=60)
    g = ev.guests[0]
    run_until(session, ev, T0 + M(9))
    assert not outbound(session, kind=OutboundKind.REMINDER)
    run_until(session, ev, T0 + M(10))
    r = outbound(session, kind=OutboundKind.REMINDER)
    assert len(r) == 1 and r[0].subject.startswith("[EV-01]")
    run_until(session, ev, T0 + M(59))
    session.refresh(g)
    assert len(outbound(session, kind=OutboundKind.REMINDER)) == 2 and g.reminders_sent == 2


def test_20_no_reminder_after_decline(session, make_event):
    ev = make_event(guests=guests_n(1), gap=10, window=60)
    reply(session, ev, "G001", "No, sorry I can't make it", T0 + M(2))
    run_until(session, ev, T0 + M(59))
    assert not outbound(session, kind=OutboundKind.REMINDER)


def test_21_no_reminder_after_dnc_even_if_queued(session, make_event):
    ev = make_event(guests=guests_n(1), gap=10, window=60)
    engine.tick(session, T0 + M(10))  # reminder queued but not yet sent
    reply(session, ev, "G001", "Stop emailing me.", T0 + M(10))
    deliver(session, T0 + M(10))
    r = outbound(session, kind=OutboundKind.REMINDER)
    assert len(r) == 1 and r[0].status == OutboundStatus.BLOCKED


def test_reminders_stop_after_reply_and_at_window_close(session, make_event):
    ev = make_event(guests=guests_n(2), gap=20, window=30)
    reply(session, ev, "G001", "yes", T0 + M(5))
    run_until(session, ev, T0 + M(31))
    assert [o.guest_id for o in outbound(session, kind=OutboundKind.REMINDER)] == [ev.guests[1].id]  # 1 reminder, 2nd would be at 40 > 30


def test_22_to_25_vip_priority_reply_order_capacity_waitlist(session, make_event):
    ev = make_event(guests=guests_n(5, vip_codes=("G005",)), capacity=5)
    reply(session, ev, "G001", "Yes, coming with my wife", T0 + M(1))      # 2 seats
    reply(session, ev, "G002", "Yes, we are three of us", T0 + M(2))       # 3 seats
    reply(session, ev, "G003", "Yes I'll attend", T0 + M(3))               # 1 seat
    reply(session, ev, "G005", "Yes, bringing my husband", T0 + M(10))     # VIP, 2 seats, replied last
    run_until(session, ev, T0 + M(45))
    st = {g.guest_code: g.status for g in ev.guests}
    # VIP first (2) -> G001 (2) -> G002 needs 3 but 1 left -> waitlisted -> G003 (1) fits (first_fit)
    assert st == {"G001": GS.CONFIRMED, "G002": GS.WAITLISTED, "G003": GS.CONFIRMED, "G004": GS.NO_REPLY, "G005": GS.CONFIRMED}
    assert sum(g.party_size for g in ev.guests if g.status == GS.CONFIRMED) == 5
    wl = outbound(session, kind=OutboundKind.WAITLIST)
    assert len(wl) == 1 and "waitlist" in wl[0].body.lower() and wl[0].subject.startswith("[EV-01]")


def test_26_27_28_vip_no_reply_escalation_and_close(session, make_event):
    ev = make_event(guests=guests_n(4, vip_codes=("G004",)))
    reply(session, ev, "G001", "yes", T0 + M(1))
    run_until(session, ev, T0 + M(45))
    assert ev.status == EventStatus.CLOSED
    g4 = next(g for g in ev.guests if g.guest_code == "G004")
    assert g4.status == GS.NO_REPLY
    esc = outbound(session, kind=OutboundKind.ESCALATION)
    assert len(esc) == 1 and esc[0].subject == "[EV-01] ESCALATION [G004]" and esc[0].to_email == "host@example.com"
    assert "G004" in esc[0].body and "Guest 4" in esc[0].body and "NOT been counted" in esc[0].body
    assert session.scalars(select(Escalation)).all()
    rep = outbound(session, kind=OutboundKind.FINAL_REPORT)[0]
    assert esc[0].id < rep.id  # escalation goes out first


def test_29_final_report_format(session, make_event):
    ev = make_event(guests=guests_n(5, vip_codes=("G004",)), capacity=3)
    reply(session, ev, "G001", "Yes, with my wife. I'm vegetarian, she is vegan.", T0 + M(1))
    reply(session, ev, "G002", "Sorry, cannot attend", T0 + M(2))
    reply(session, ev, "G003", "Yes, we are three", T0 + M(3))
    reply(session, ev, "G005", "maybe", T0 + M(4))
    run_until(session, ev, T0 + M(45))
    rep = outbound(session, kind=OutboundKind.FINAL_REPORT)
    assert len(rep) == 1 and rep[0].subject == "[EV-01] Final headcount" and rep[0].to_email == "host@example.com"
    body = rep[0].body
    for line in ["G001 | ATTENDING | 2", "G002 | DECLINED | 0", "G003 | WAITLISTED | 0", "G004 | NO_REPLY | 0", "G005 | NOT_ATTENDING | 0"]:
        assert line in body
    assert "Total headcount (incl. plus-ones): 2" in body
    assert "Vegetarian: 1" in body and "Vegan: 1" in body
    assert "VIP escalations (not counted above): G004" in body
    stored = session.scalar(select(EventReport))
    assert stored.data["totals"]["total_headcount"] == 2


def test_dietary_counts_only_confirmed(session, make_event):
    ev = make_event(guests=guests_n(2), capacity=1)
    reply(session, ev, "G001", "Yes, I am vegan", T0 + M(1))
    reply(session, ev, "G002", "Yes, I am vegetarian", T0 + M(2))  # waitlisted
    run_until(session, ev, T0 + M(45))
    rep = session.scalar(select(EventReport))
    assert rep.data["dietary"] == {"Vegan": 1}


def test_34_late_response_ignored(session, make_event):
    ev = make_event()
    run_until(session, ev, T0 + M(45))
    rec, g = reply(session, ev, "G001", "Yes I'll come!", T0 + M(50))
    assert rec.match_status == InboundMatch.LATE and g.status == GS.NO_REPLY


def test_35_contradictory_response(session, make_event):
    ev = make_event()
    _, g = reply(session, ev, "G001", "Yes I'll be there. Actually no, I can't attend.", T0 + M(2))
    assert g.status == GS.CLARIFICATION_PENDING


def test_unrelated_email_does_not_change_state(session, make_event):
    ev = make_event()
    rec, g = reply(session, ev, "G001", "Yes!", T0 + M(2), from_email="stranger@else.test", subject="Hello")
    assert rec.match_status == InboundMatch.UNMATCHED and g.status == GS.INVITED


def test_change_of_mind_and_update(session, make_event):
    ev = make_event()
    reply(session, ev, "G001", "Yes, coming", T0 + M(1))
    _, g = reply(session, ev, "G001", "Actually I'll bring my wife too", T0 + M(5))
    assert g.status == GS.ATTENDING and g.plus_ones == 1 and g.reply_order_at == T0 + M(1)  # keeps place in line
    _, g = reply(session, ev, "G001", "Sorry, I can't make it after all", T0 + M(6))
    assert g.status == GS.DECLINED


def test_invalid_transition_rejected(session, make_event):
    ev = make_event()
    run_until(session, ev, T0 + M(45))
    g = ev.guests[0]
    try:
        engine.set_status(session, g, GS.ATTENDING, "x")
        raise AssertionError
    except engine.InvalidTransition:
        pass
