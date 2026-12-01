"""HTTP API: upload -> validate -> create -> start -> simulated replies -> close -> report."""
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.models import OutboundKind

from .conftest import TEMPLATE, make_workbook, outbound

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def client():
    return TestClient(app)


def test_invalid_upload_notifies_host_and_creates_nothing(session):
    c = client()
    bad = make_workbook(guests=[("G001", "Neha", None, "Yes")])
    r = c.post("/api/uploads/validate", files={"file": ("guests.xlsx", bad, XLSX)})
    j = r.json()
    assert r.status_code == 200 and not j["ok"] and j["host_notified"] == "host@example.com"
    assert any("no email" in e["text"] for e in j["errors"])
    assert c.post("/api/events", files={"file": ("guests.xlsx", bad, XLSX)}).status_code == 422
    assert c.get("/api/events").json() == []
    assert len(outbound(session, kind=OutboundKind.VALIDATION_FAILURE)) == 1
    assert not outbound(session, kind=OutboundKind.INVITATION)


def test_full_flow_over_http(session):
    c = client()
    wb = make_workbook(guests=[("G001", "Neha Joshi", "neha@mail.test", "Yes"), ("G002", "Ravi", "ravi@mail.test", "No")],
                       event=("EV-07", "Diwali Dinner", 2, "host@mail.test", 15, 45))
    assert c.post("/api/uploads/validate", files={"file": ("g.xlsx", wb, XLSX)}).json()["ok"]
    ev = c.post("/api/events", files={"file": ("g.xlsx", wb, XLSX)}).json()
    assert ev["status"] == "DRAFT" and ev["invited"] == 2
    assert c.post("/api/events", files={"file": ("g.xlsx", wb, XLSX)}).status_code == 409  # event ID reused
    assert c.post("/api/events/EV-07/start", json={}).json()["queued_invitations"] == 2
    assert c.post("/api/events/EV-07/start", json={}).status_code == 409
    r = c.post("/api/events/EV-07/simulate-reply", json={"guest_code": "G002", "body": "Yes with my wife, she is vegetarian"}).json()
    assert r["guest"]["status"] == "ATTENDING" and r["guest"]["party_size"] == 2
    assert c.get("/api/events/EV-07/report").status_code == 404
    closed = c.post("/api/events/EV-07/close").json()
    assert closed["status"] == "CLOSED" and closed["confirmed_headcount"] == 2
    rep = c.get("/api/events/EV-07/report").json()
    assert "G001 | NO_REPLY | 0" in rep["body"] and "G002 | ATTENDING | 2" in rep["body"]
    assert rep["vip_escalations"] == ["G001"]
    assert "G002,Ravi,No,ATTENDING,2,1" in c.get("/api/events/EV-07/report.csv").text
    emails = c.get("/api/events/EV-07/emails").json()
    kinds = {o["kind"] for o in emails["outbound"]}
    assert {"INVITATION", "ESCALATION", "FINAL_REPORT"} <= kinds
    assert emails["inbound"][0]["interpretation"]["attendance"] == "ATTENDING"
    assert c.get("/api/dashboard").json()["totals"]["completed"] == 1


def test_template_upload_over_http():
    if not TEMPLATE.exists():
        return
    r = client().post("/api/uploads/validate", files={"file": (TEMPLATE.name, TEMPLATE.read_bytes(), XLSX)}).json()
    assert r["ok"] and r["event"]["event_code"] == "EV-01" and r["summary"]["guest_count"] == 1


def test_auth_token_enforced(monkeypatch):
    monkeypatch.setattr(settings, "app_access_token", "s3cret")
    c = client()
    assert c.get("/api/events").status_code == 401
    assert c.get("/api/events", headers={"Authorization": "Bearer s3cret"}).status_code == 200
    assert c.get("/api/health").status_code == 200  # health stays public, exposes no guest data


def test_simulation_disabled_in_live_mode(monkeypatch, session):
    c = client()
    wb = make_workbook()
    c.post("/api/events", files={"file": ("g.xlsx", wb, XLSX)})
    monkeypatch.setattr(settings, "email_mode", "live")
    r = c.post("/api/events/EV-01/simulate-reply", json={"guest_code": "G001", "body": "yes"})
    assert r.status_code == 403
    r = c.post("/api/events/EV-01/start", json={})
    assert r.status_code == 400  # live mode not configured / not confirmed


def test_oversized_upload_rejected(monkeypatch):
    monkeypatch.setattr(settings, "max_upload_bytes", 100)
    r = client().post("/api/uploads/validate", files={"file": ("g.xlsx", make_workbook(), XLSX)})
    assert r.status_code == 413


def test_host_corrects_a_misread_answer(session):
    c = client()
    wb = make_workbook(guests=[("G001", "Neha", "neha@mail.test", "No")], event=("EV-08", "Lunch", 10, "host@mail.test", 15, 45))
    c.post("/api/events", files={"file": ("g.xlsx", wb, XLSX)})
    c.post("/api/events/EV-08/start", json={})
    r = c.post("/api/events/EV-08/simulate-reply", json={"guest_code": "G001", "body": "hmm, we'll see"}).json()
    assert r["guest"]["status"] == "CLARIFICATION_PENDING"
    r = c.post("/api/events/EV-08/guests/G001/answer", json={"attending": True, "plus_ones": 2, "dietary": ["Jain"]})
    g = r.json()["guest"]
    assert r.status_code == 200 and g["status"] == "ATTENDING" and g["party_size"] == 3 and [d["label"] for d in g["dietary"]] == ["Jain"]
    assert c.post("/api/events/EV-08/guests/G001/answer", json={"attending": True, "plus_ones": 99}).status_code == 422
    assert c.post("/api/events/EV-08/guests/G001/answer", json={"attending": True, "dietary": ["Pizza"]}).status_code == 422
    c.post("/api/events/EV-08/close")
    assert c.post("/api/events/EV-08/guests/G001/answer", json={"attending": False}).status_code == 409
    assert "G001 | ATTENDING | 3" in c.get("/api/events/EV-08/report").json()["body"]


def test_live_activity_feed(session):
    c = client()
    start = c.get("/api/activity").json()
    assert start["items"] == []
    wb = make_workbook(guests=[("G001", "Neha Joshi", "neha@mail.test", "No")], event=("EV-09", "Tea", 10, "host@mail.test", 15, 45))
    c.post("/api/events", files={"file": ("g.xlsx", wb, XLSX)})
    c.post("/api/events/EV-09/start", json={})
    c.post("/api/events/EV-09/simulate-reply", json={"guest_code": "G001", "body": "Coming with my husband, he is vegan"})
    feed = c.get(f"/api/activity?after={start['last']}").json()
    (item,) = feed["items"]
    assert item["guest_name"] == "Neha Joshi" and item["event_name"] == "Tea"
    assert item["reading"]["attendance"] == "ATTENDING" and item["reading"]["plus_ones"] == 1 and item["reading"]["dietary"] == ["Vegan"]
    assert c.get(f"/api/activity?after={feed['last']}").json()["items"] == []


def test_undo_host_answer_restores_exactly(session):
    c = client()
    wb = make_workbook(guests=[("G001", "Neha", "neha@mail.test", "No")], event=("EV-10", "Brunch", 10, "host@mail.test", 15, 45))
    c.post("/api/events", files={"file": ("g.xlsx", wb, XLSX)})
    c.post("/api/events/EV-10/start", json={})
    before = c.post("/api/events/EV-10/simulate-reply", json={"guest_code": "G001", "body": "maybe"}).json()["guest"]
    c.post("/api/events/EV-10/guests/G001/answer", json={"attending": True, "plus_ones": 2})
    g = c.post("/api/events/EV-10/guests/G001/answer/undo").json()["guest"]
    for k in ("status", "status_reason", "plus_ones", "dietary", "reply_order_at", "last_reply_at"):
        assert g[k] == before[k], k
    assert c.post("/api/events/EV-10/guests/G001/answer/undo").status_code == 409  # only once


def test_fix_bounced_address_resends_invitation(session):
    from app.models import OutboundStatus
    c = client()
    wb = make_workbook(guests=[("G001", "Neha", "neha@mail.test", "No"), ("G002", "Ravi", "ravi@mail.test", "No")],
                       event=("EV-11", "Lunch", 10, "host@mail.test", 15, 45))
    c.post("/api/events", files={"file": ("g.xlsx", wb, XLSX)})
    c.post("/api/events/EV-11/start", json={})
    inv = [o for o in outbound(session, kind=OutboundKind.INVITATION) if o.to_email == "neha@mail.test"][0]
    inv.status = OutboundStatus.BOUNCED
    session.commit()
    assert c.post("/api/events/EV-11/guests/G001/email", json={"email": "not an email"}).status_code == 422
    assert c.post("/api/events/EV-11/guests/G001/email", json={"email": "ravi@mail.test"}).status_code == 409
    r = c.post("/api/events/EV-11/guests/G001/email", json={"email": "Neha.J@Mail.test"}).json()
    assert r["resent"] and r["guest"]["email"] == "neha.j@mail.test" and not r["guest"]["delivery_failed"]
    session.expire_all()
    inv = [o for o in outbound(session, kind=OutboundKind.INVITATION) if o.guest_id == inv.guest_id][0]
    assert inv.status == OutboundStatus.QUEUED and inv.to_email == "neha.j@mail.test"


def test_tick_endpoint_runs_work_and_checks_secret(session, monkeypatch):
    c = client()
    assert "sent" in c.post("/api/tick").json()               # open app: allowed, runs one round
    assert "skipped" in c.post("/api/tick").json()            # throttled right after
    monkeypatch.setattr(settings, "app_access_token", "s3cret")
    monkeypatch.setattr(settings, "cron_secret", "cron-key")
    assert c.post("/api/tick").status_code == 401             # protected deployment, no key
    assert c.post("/api/tick", headers={"Authorization": "Bearer cron-key"}).status_code == 200


def test_sender_who_is_also_guest_can_reply(session, monkeypatch):
    """The mailbox that sends is also on the guest list: copies of our own mail are ignored, real replies count."""
    from app import engine
    from app.db import utcnow
    from app.email.providers import IncomingMail
    from app.models import InboundMatch, OutboundEmail
    monkeypatch.setattr(settings, "email_from_address", "me@realmail.in")
    c = client()
    wb = make_workbook(guests=[("G001", "Me", "me@realmail.in", "Yes")], event=("EV-12", "Supper", 10, "me@realmail.in", 15, 45))
    c.post("/api/events", files={"file": ("g.xlsx", wb, XLSX)})
    c.post("/api/events/EV-12/start", json={})
    inv = session.query(OutboundEmail).filter_by(kind="INVITATION").one()
    copy = engine.handle_inbound(session, IncomingMail(inv.message_id, "me@realmail.in", inv.subject, inv.body, "", utcnow()), utcnow())
    assert copy.match_status == InboundMatch.IGNORED
    stray = engine.handle_inbound(session, IncomingMail("<other@x>", "me@realmail.in", "hello", "note to self", "", utcnow()), utcnow())
    assert stray.match_status == InboundMatch.IGNORED
    reply = engine.handle_inbound(session, IncomingMail("<rep@x>", "me@realmail.in", "Re: " + inv.subject, "Yes, I'll be there", inv.message_id, utcnow()), utcnow())
    session.commit()
    assert reply.match_status == InboundMatch.MATCHED and "ATTENDING" in reply.decision
