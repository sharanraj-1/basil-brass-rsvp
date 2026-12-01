"""End-to-end simulation: 110 guests across 4 overlapping events, checked against an independent oracle.

Every guest follows a scripted behaviour. The expected outcome of each script is written down here from
the business rules (not read back from the engine), then the whole system runs on a driven clock in
"live" mode with the provider replaced by a recorder that injects transient and permanent failures.
Replies due in the same minute, duplicate deliveries and the scheduler tick run concurrently in threads.

Checked afterwards, from what actually reached the provider and what is in the database:
capacity, every communication restriction, escalations, final report lines/totals/dietary, idempotency.
"""
import random
import re
import threading
from collections import Counter, defaultdict
from datetime import timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError

from app import db, engine
from app.config import settings
from app.email import providers
from app.email.providers import IncomingMail
from app.excel import parse_workbook
from app.models import Event, EventReport, EventStatus, Guest, InboundEmail, InboundMatch, OutboundEmail, OutboundStatus

from .conftest import T0, deliver, make_workbook

M = lambda n: timedelta(minutes=n)  # noqa: E731
YES = "Yes, I'll be there."

# behaviour -> (messages as (minute offset from first reply, text, kind), expected status before allocation,
#               plus_ones, dietary counts, index of the message whose time is the "said yes" time, opted out)
B = {
    "yes":          ([(0, "Yes, I'll be attending.", "")], "ATTENDING", 0, {}, 0, False),
    "plus1":        ([(0, "I'll bring my wife.", "")], "ATTENDING", 1, {}, 0, False),
    "plus2":        ([(0, "Yes, I'm coming and bringing two colleagues.", "")], "ATTENDING", 2, {}, 0, False),
    "diet":         ([(0, "Yes, I'll be there. I am vegetarian. No dairy, please.", "")], "ATTENDING", 0, {"Vegetarian": 1, "Dairy-free": 1}, 0, False),
    "plus1_diet":   ([(0, "I'll bring my wife, she is vegetarian", "")], "ATTENDING", 1, {"Vegetarian": 1}, 0, False),
    "nut":          ([(0, "Count me in, I have a nut allergy.", "")], "ATTENDING", 0, {"Nut allergy": 1}, 0, False),
    "decline":      ([(0, "Sorry, I cannot attend.", "")], "DECLINED", 0, {}, None, False),
    "maybe_yes":    ([(0, "Maybe, I'll confirm.", ""), (3, YES, "")], "ATTENDING", 0, {}, 1, False),
    "maybe_unclear": ([(0, "I am not sure yet.", ""), (3, "Possibly, depends on my schedule.", "")], "NOT_ATTENDING", 0, {}, None, False),
    "maybe_silent": ([(0, "Maybe, I'll confirm.", "")], "NOT_ATTENDING", 0, {}, None, False),
    "contradict":   ([(0, "Yes but no, I am not coming.", ""), (3, "Sorry, I cannot attend.", "")], "DECLINED", 0, {}, None, False),
    "big_party":    ([(0, "Yes I will come. We are a party of 12 people.", ""), (3, YES, "")], "ATTENDING", 0, {}, 1, False),
    "flip":         ([(0, "Sorry, I cannot attend.", ""), (3, "Actually my plans changed, I can come after all. Yes, I'll be there.", "")], "ATTENDING", 0, {}, 1, False),
    "update":       ([(0, "Yes, I'll be attending.", ""), (3, "My wife will join me too, she is vegetarian.", "")], "ATTENDING", 1, {"Vegetarian": 1}, 0, False),
    "dup":          ([(0, "Yes, I'll be attending.", "dup")], "ATTENDING", 0, {}, 0, False),
    "optout_no":    ([(0, "I can't make it. Please don't email me again.", "")], "DECLINED", 0, {}, None, True),
    "optout_only":  ([(0, "Please remove me from your mailing list.", "")], "NOT_ATTENDING", 0, {}, None, True),
    "ooo":          ([(0, "I am away until next week.", "ooo")], "NO_REPLY", 0, {}, None, False),
    "silent":       ([], "NO_REPLY", 0, {}, None, False),
    "late":         ([(0, YES, "late")], "NO_REPLY", 0, {}, None, False),
}
NO_REMINDER_AFTER_FIRST = {k for k, v in B.items() if v[0] and v[0][0][2] not in ("ooo", "late")}
EVENTS = [  # code, guests, capacity, gap, window
    ("EV-SIM1", 35, 25, 10, 45),
    ("EV-SIM2", 30, 18, 8, 40),
    ("EV-SIM3", 25, 30, 12, 50),
    ("EV-SIM4", 20, 12, 5, 30),
]
HOST = "host@basilbrass.in"


def _plan(seed):
    """Build the guest lists and every inbound message. Returns events, guests, messages."""
    rnd = random.Random(seed)
    names = list(B)
    guests, msgs = [], []
    shared = []
    for e_i, (code, n, cap, gap, window) in enumerate(EVENTS):
        for i in range(1, n + 1):
            gc = f"G{i:03d}"
            email = f"{code.lower()}.{gc.lower()}@guestmail.in"
            if e_i == 1 and i <= 5:  # same people invited to EV-SIM1 and EV-SIM2: duplicate address across events
                email = shared[i - 1]
            if e_i == 0 and i <= 5:
                shared.append(email)
            kind = "normal"
            if i == n:  # reserved sample domain: must never reach the provider
                email, kind = f"{gc.lower()}@example.com", "blocked"
            elif i == n - 1:  # provider rejects permanently
                kind = "perm"
            vip = i in (1, 2, n) or rnd.random() < 0.12
            beh = "silent" if kind != "normal" else (["silent", "yes"][i % 2] if i <= 2 else rnd.choice(names))
            g = dict(event=code, code=gc, email=email, vip=vip, beh=beh, kind=kind, cap=cap, gap=gap, window=window)
            guests.append(g)
            t1 = rnd.randint(2, window - 10)
            for j, (off, text, flag) in enumerate(B[beh][0]):
                at = window + 2 if flag == "late" else t1 + off
                subj = f"Automatic reply: [{code}] Invitation" if flag == "ooo" else f"Re: [{code}] Invitation"
                mid = f"<{code}-{gc}-{j}@guestmail.in>"
                use_thread = rnd.random() < 0.3 and flag == ""
                copies = 3 if flag == "dup" else 1
                for _ in range(copies):
                    msgs.append(dict(at=at, guest=g, text=text, subject=subj, mid=mid, thread=use_thread, idx=j))
    # noise: unknown sender, ambiguous sender (on two open events, no event ID), bounce-looking mail with no reference
    msgs.append(dict(at=6, guest=None, from_email="stranger@guestmail.in", text="yes", subject="Re: party", mid="<n1@x>"))
    msgs.append(dict(at=7, guest=None, from_email=shared[0], text="Yes, I'll be attending.", subject="Re: your event", mid="<n2@x>"))
    msgs.append(dict(at=8, guest=None, from_email="mailer-daemon@guestmail.in", text="Undeliverable", subject="Undeliverable: hello", mid="<n3@x>"))
    return guests, msgs


def _expected(guests, msgs):
    """Independent oracle: final status, party and seat allocation per guest, from the rules alone."""
    exp = {}
    by_event = defaultdict(list)
    for g in guests:
        _, status, plus, diet, order_idx, _ = B[g["beh"]]
        t = None
        if order_idx is not None:
            t = next(m["at"] for m in msgs if m["guest"] is g and m["idx"] == order_idx)
        exp[(g["event"], g["code"])] = dict(status=status, party=1 + plus, diet=diet, t=t, vip=g["vip"])
        if status == "ATTENDING":
            by_event[g["event"]].append(g)
    for code, _, cap, _, _ in EVENTS:
        left = cap
        order = sorted(by_event[code], key=lambda g: (not g["vip"], exp[(code, g["code"])]["t"], g["code"]))
        for g in order:
            e = exp[(code, g["code"])]
            if e["party"] <= left:
                left -= e["party"]
                e["status"] = "CONFIRMED"
            else:
                e["status"] = "WAITLISTED"
    return exp


def _run(fn, attempts=200):
    """Run fn(session) in its own session, retrying on SQLite write conflicts like a real worker would."""
    last = None
    for _ in range(attempts):
        s = db.SessionLocal()
        try:
            fn(s)
            s.commit()
            return None
        except (OperationalError, IntegrityError) as exc:
            s.rollback()
            last = exc
        except Exception as exc:  # a real bug: surface it
            s.rollback()
            return exc
        finally:
            s.close()
    return last


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_simulation_110_guests(seed, session, monkeypatch):
    guests, msgs = _plan(seed)
    assert len(guests) >= 100
    exp = _expected(guests, msgs)

    monkeypatch.setattr(settings, "email_mode", "live")
    monkeypatch.setattr(settings, "email_live_acknowledged", True)
    for k in ["email_from_address", "smtp_host", "smtp_username", "smtp_password", "imap_host", "imap_username", "imap_password"]:
        monkeypatch.setattr(settings, k, "rsvp@basilbrass.test" if "address" in k else "x")

    rnd = random.Random(seed * 101)
    perm = {g["email"] for g in guests if g["kind"] == "perm"}
    clock = {"now": T0}
    sent = []  # (minute, to, subject) for everything the provider accepted, in order

    def provider(*, to_email, subject, body, message_id, in_reply_to):
        if to_email in perm:
            raise providers.PermanentSendError("550 mailbox does not exist")
        if rnd.random() < 0.2:
            raise providers.TransientSendError("421 try again later")
        sent.append((clock["now"], to_email, subject))

    for code, n, cap, gap, window in EVENTS:
        rows = [(g["code"], f"Guest {g['code']}", g["email"], "Yes" if g["vip"] else "No") for g in guests if g["event"] == code]
        res = parse_workbook(make_workbook(rows, (code, f"Dinner {code}", cap, HOST, gap, window)), "sim.xlsx")
        assert res.ok, [str(e) for e in res.errors]
        ev = engine.create_event(session, res, "sim.xlsx")
        session.commit()
        engine.start_event(session, ev, T0)
        session.commit()

    errors = []
    last_minute = max(w for *_, w in EVENTS) + 40
    with patch("app.email.providers.send_live", side_effect=provider), \
         patch("smtplib.SMTP", side_effect=AssertionError("real SMTP used")), \
         patch("smtplib.SMTP_SSL", side_effect=AssertionError("real SMTP used")):
        for minute in range(0, last_minute + 1):
            now = T0 + M(minute)
            clock["now"] = now
            batch = [m for m in msgs if m["at"] == minute]

            def handle(m, now=now):
                def fn(s):
                    if m["guest"] is None:
                        mail = IncomingMail(m["mid"], m["from_email"], m["subject"], m["text"], "", now)
                    else:
                        g = m["guest"]
                        irt, subj = "", m["subject"]
                        if m["thread"]:
                            irt = s.scalar(select(OutboundEmail.message_id).join(Guest, OutboundEmail.guest_id == Guest.id).join(Event)
                                           .where(Event.event_code == g["event"], Guest.guest_code == g["code"], OutboundEmail.kind == "INVITATION"))
                            subj = "Re: Invitation"
                        mail = IncomingMail(m["mid"], g["email"], subj, m["text"] + "\n\nOn Mon, Basil & Brass wrote:\n> quoted", irt, now)
                    engine.handle_inbound(s, mail, now, source="sim")
                err = _run(fn)
                if err:
                    errors.append((m.get("mid"), repr(err)))

            def tick(now=now):
                err = _run(lambda s: engine.tick(s, now))
                if err:
                    errors.append(("tick", repr(err)))

            threads = [threading.Thread(target=handle, args=(m,)) for m in batch] + [threading.Thread(target=tick)]
            [t.start() for t in threads]
            [t.join() for t in threads]
            deliver(session, now)
    assert errors == []

    # ------------------------------------------------------------------ verification
    session.expire_all()
    events = {e.event_code: e for e in session.scalars(select(Event)).all()}
    outs = session.scalars(select(OutboundEmail)).all()
    sent_index = {(to, subj): i for i, (_, to, subj) in enumerate(sent)}
    guest_emails = {g["email"] for g in guests}
    waitlisted_seen = 0

    # Nothing left in flight; failures only where the scenario made them.
    assert not [o for o in outs if o.status in (OutboundStatus.QUEUED, OutboundStatus.RETRY, OutboundStatus.SENDING, OutboundStatus.UNKNOWN)]
    assert {o.to_email for o in outs if o.status == OutboundStatus.FAILED} == perm
    assert {o.to_email for o in outs if o.status == OutboundStatus.BLOCKED and o.last_error.startswith("reserved")} == {g["email"] for g in guests if g["kind"] == "blocked"}
    assert not any(to.endswith("example.com") for _, to, _ in sent), "a sample address reached the provider"
    # Only guests and the host ever receive mail: never the caterer or anyone else.
    assert {to for _, to, _ in sent} <= guest_emails | {HOST}
    # Idempotency: one outbox row per key, and each row reached the provider at most once (per-kind caps below).
    assert len(outs) == len({o.idempotency_key for o in outs})
    assert sum(1 for o in outs if o.status == OutboundStatus.SENT) == len(sent)

    for code, n, cap, gap, window in EVENTS:
        ev = events[code]
        assert ev.status == EventStatus.CLOSED
        rows = {g.guest_code: g for g in ev.guests}
        tag = f"[{code}]"
        ev_sent = [(t, to, subj) for t, to, subj in sent if tag in subj]

        # 1. Capacity
        seated = sum(g.party_size for g in ev.guests if g.status == "CONFIRMED")
        assert seated <= cap

        # 2. Every guest's final state matches the oracle (status, party, dietary)
        for gc, g in rows.items():
            e = exp[(code, gc)]
            assert g.status == e["status"], (code, gc, g.status, e, [m["text"] for m in msgs if m["guest"] and m["guest"]["event"] == code and m["guest"]["code"] == gc])
            if g.status in ("CONFIRMED", "WAITLISTED"):
                assert g.party_size == e["party"], (code, gc)
                assert Counter({d["label"]: d["count"] for d in g.dietary}) == Counter(e["diet"]), (code, gc, g.dietary)
        waitlisted_seen += sum(1 for g in rows.values() if g.status == "WAITLISTED")

        # 3. Communication restrictions, from what the provider actually received
        plan = {g["code"]: g for g in guests if g["event"] == code}
        for gc, g in rows.items():
            mine = [(t, subj) for t, to, subj in ev_sent if to == g.email]
            kinds = Counter("REMINDER" if "Reminder" in s else "CLARIFY" if "confirm your attendance" in s else "WAITLIST" if "waitlist" in s.lower() else "INVITE" for _, s in mine)
            assert kinds["INVITE"] <= 1 and kinds["REMINDER"] <= 2 and kinds["CLARIFY"] <= 1 and kinds["WAITLIST"] <= 1, (code, gc, kinds)
            beh = plan[gc]["beh"]
            first_reply = min((T0 + M(m["at"]) for m in msgs if m["guest"] is plan[gc]), default=None)
            reminders = sorted(t for t, s in mine if "Reminder" in s)
            for t in reminders:
                assert t < ev.closes_at, (code, gc, "reminder after close")
                if beh in NO_REMINDER_AFTER_FIRST:
                    assert t < first_reply, (code, gc, beh, "reminder after the guest replied")
            contacts = sorted(t for t, s in mine if "Reminder" in s or "Invitation" in s)
            for a, b in zip(contacts, contacts[1:]):
                assert b - a >= M(gap), (code, gc, "reminder gap")
            if kinds["CLARIFY"]:
                assert any(m["guest"] is plan[gc] and B[beh][0][m["idx"]][1] in ("Maybe, I'll confirm.", "I am not sure yet.", "Yes but no, I am not coming.", "Yes I will come. We are a party of 12 people.") for m in msgs), (code, gc, beh)
            if B[beh][5]:  # opted out: nothing at all after the opt-out
                opt_at = T0 + M(min(m["at"] for m in msgs if m["guest"] is plan[gc]))
                assert not [t for t, _ in mine if t >= opt_at], (code, gc, "mail after opt-out")
            assert (kinds["WAITLIST"] == 1) == (g.status == "WAITLISTED" and not g.do_not_contact), (code, gc)

        # 4. Escalations: exactly the silent VIPs, each before the final report
        esc_expected = {gc for gc, g in rows.items() if g.is_vip and g.status == "NO_REPLY"}
        esc_sent = {re.search(r"ESCALATION \[(\w+)\]", s).group(1) for _, to, s in ev_sent if "ESCALATION" in s and to == HOST}
        assert esc_sent == esc_expected and esc_expected
        report_subj = f"{tag} Final headcount"
        assert [s for _, _, s in ev_sent].count(report_subj) == 1
        for gc in esc_expected:
            assert sent_index[(HOST, f"{tag} ESCALATION [{gc}]")] < sent_index[(HOST, report_subj)]

        # 5. Final report is exact
        rep = session.scalar(select(EventReport).where(EventReport.event_id == ev.id))
        label = {"CONFIRMED": "ATTENDING"}
        for gc, g in rows.items():
            e = exp[(code, gc)]
            party = e["party"] if e["status"] == "CONFIRMED" else 0
            assert f"{gc} | {label.get(e['status'], e['status'])} | {party}" in rep.body.splitlines()
        exp_head = sum(e["party"] for (c, _), e in exp.items() if c == code and e["status"] == "CONFIRMED")
        assert rep.data["totals"]["total_headcount"] == exp_head == seated
        assert f"Total headcount (incl. plus-ones): {exp_head}" in rep.body
        exp_diet = Counter()
        for (c, _), e in exp.items():
            if c == code and e["status"] == "CONFIRMED":
                exp_diet.update(e["diet"])
        assert Counter(rep.data["dietary"]) == exp_diet

        # 6. Late replies were stored but changed nothing
        late = session.scalars(select(InboundEmail).where(InboundEmail.event_id == ev.id, InboundEmail.match_status == InboundMatch.LATE)).all()
        assert len(late) == sum(1 for g in plan.values() if g["beh"] == "late")

    # Duplicate deliveries processed once; noise matched to nobody.
    assert len(session.scalars(select(InboundEmail)).all()) == len({m["mid"] for m in msgs})
    unmatched = {i.message_id: i.match_method for i in session.scalars(select(InboundEmail).where(InboundEmail.match_status == InboundMatch.UNMATCHED))}
    assert unmatched == {"<n1@x>": "unknown-sender", "<n2@x>": "ambiguous-sender"}
    assert waitlisted_seen > 0  # the scenario really put pressure on capacity
    st = Counter(g.status for e in events.values() for g in e.guests)
    print(f"\nseed {seed}: {len(guests)} guests, {len(msgs)} inbound, {len(sent)} accepted by provider, "
          f"{sum(o.attempts for o in outs) - len(outs)} retries, final states {dict(st)}, "
          f"headcount/capacity {[(r.data['event_code'], r.data['totals']['total_headcount'], r.data['totals']['venue_capacity']) for r in session.scalars(select(EventReport))]}, "
          f"behaviours used {len({g['beh'] for g in guests})}/{len(B)}")
