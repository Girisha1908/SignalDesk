"""Feature 7: the Monday digest (page, Send now, cron endpoint, get_digest)."""

import json
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app import config, db
from app.main import app
from app.models import OutboxEmail
from app.services import digest
from scripts import seed as seed_script

KEY = "sd_feature7_digest_key_hhhh"
TOKEN = "in_feature7_digest_token_iiii"
ADMIN = ("admin@northwind.demo", "admin-pass-123")
MEMBER = ("liam@northwind.demo", "admin-pass-123")
HX = {"HX-Request": "true"}
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
               "MCP-Protocol-Version": "2025-06-18"}
# Saturday 12 Dec 2026, 09:00 IST: the 7 days before it hold both seeded risks.
NOW = seed_script.on(12, 12, 9)


@pytest.fixture(autouse=True)
def demo_mode(monkeypatch):
    monkeypatch.setattr(config, "SMTP_HOST", "")
    monkeypatch.setattr(config, "SMTP_FROM", "")


@pytest.fixture(scope="module")
def ws(database):
    session = db.new_session()
    try:
        result = seed_script.seed(session, api_key=KEY, admin_password=ADMIN[1],
                                  customer_password="cust-pass-123", inbound_token=TOKEN)
        session.commit()
        return result.workspace_id
    finally:
        session.close()


def query(fn):
    session = db.new_session()
    try:
        return fn(session)
    finally:
        session.close()


def digests(ws_id):
    return query(lambda s: s.scalars(select(OutboxEmail).where(OutboxEmail.workspace_id == ws_id,
                                                               OutboxEmail.kind == "digest")
                                     .order_by(OutboxEmail.id)).all())


def browser(creds):
    c = TestClient(app, follow_redirects=False)
    assert c.post("/app/login", data={"email": creds[0], "password": creds[1]}).status_code == 303
    return c


def test_digest_numbers_match_the_seed(ws):
    d = query(lambda s: digest.build(s, ws, now=NOW))
    assert d.week == date(2026, 12, 7)  # the Monday of that week
    assert d.new_requests == []  # both seeded requests are from November
    assert [(r["account"], r["title"]) for r in d.new_risks] == [
        ("Tunebox Audio", "Card adoption stuck at 40% of staff"),
        ("Lumen Jewels", "Rival offered a free plan before renewal")]
    assert d.arr_at_risk == 12_00_000 + 9_00_000  # Tunebox + Lumen, each once
    assert [(r["title"], r["arr"]) for r in d.top_requests] == [
        ("Auto-map GL codes on card spends", 18_00_000 + 15_00_000),
        ("Slack alerts for declined cards", 12_00_000)]
    assert "New risks (2). ARR at risk: ₹21L" in d.text
    assert "1. Auto-map GL codes on card spends (₹33L ARR, planned)" in d.text
    # Waiting on us, at real time: the GL request was planned 34 days ago.
    live = query(lambda s: digest.build(s, ws))
    assert {w["account"] for w in live.waiting} == {"Zippy Rides", "Deskhive Coworking"}
    assert "- Zippy Rides: Auto-map GL codes on card spends (planned, 34 days, ₹18L ARR)" in live.text
    # A week later the risks are no longer new.
    assert query(lambda s: digest.build(s, ws, now=NOW + timedelta(days=8))).new_risks == []


def test_page_overview_card_and_mcp(client, ws):
    html = browser(ADMIN).get("/app/digest").text
    assert "Your week in SignalDesk" in html and "Send now" in html and "liam@northwind.demo" in html
    assert "Send now" not in browser(MEMBER).get("/app/digest").text
    assert "ARR AT RISK" in browser(ADMIN).get("/app").text
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_digest", "arguments": {}}}
    result = client.post(f"/mcp/k/{KEY}", json=body, headers=MCP_HEADERS).json()["result"]
    out = json.loads(result["content"][0]["text"])
    assert out["arr_at_risk"] == 21_00_000 and "Top requests by ARR" in out["text"]
    assert {w["account"] for w in out["waiting"]} == {"Zippy Rides", "Deskhive Coworking"}


def test_cron_rejects_a_bad_token(ws):
    c = TestClient(app)
    assert c.post("/cron/digest/not-the-token").status_code == 401
    assert c.post(f"/cron/digest/{KEY}").status_code == 401  # the MCP key is not the cron token
    assert digests(ws) == []


def test_cron_sends_once_per_week(ws):
    c = TestClient(app)
    first = c.post(f"/cron/digest/{TOKEN}")
    assert first.status_code == 200 and first.json()["queued"] == 2
    rows = digests(ws)
    assert sorted(r.to_email for r in rows) == ["admin@northwind.demo", "liam@northwind.demo"]
    assert {r.status for r in rows} == {"logged"}  # demo mode, no SMTP
    assert all(r.request_id is None and r.contact_id is None for r in rows)
    assert "ops@zippyrides.demo" not in {r.to_email for r in rows}  # never customers
    again = c.post(f"/cron/digest/{TOKEN}")
    assert again.status_code == 200 and again.json()["queued"] == 0
    # "Send now" follows the same once-a-week rule.
    assert browser(ADMIN).post("/app/x/digest/send", headers=HX).status_code == 400
    assert len(digests(ws)) == 2
    assert "This week's digest has gone to everyone" in browser(ADMIN).get("/app/digest").text


def test_member_cannot_send_and_next_week_sends_again(ws):
    assert browser(MEMBER).post("/app/x/digest/send", headers=HX).status_code == 403
    session = db.new_session()
    try:
        ids = digest.queue(session, ws, "system", now=datetime.now(timezone.utc) + timedelta(days=7))
        session.commit()
    finally:
        session.close()
    assert len(ids) == 2 and len(digests(ws)) == 4


def test_outbox_lists_digest_emails(ws):
    html = browser(ADMIN).get("/app/outbox").text
    assert "Monday digest" in html
    email_id = digests(ws)[0].id
    assert "Your week in SignalDesk" in browser(ADMIN).get(f"/app/outbox/{email_id}").text
