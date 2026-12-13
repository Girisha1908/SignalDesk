"""Feature 4: 'planned' / 'shipped' emails, previewed and confirmed by an admin."""

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app.services.outbox import FOOTER
from app import config, db
from app.main import app
from app.models import AccountContact, FeatureRequest, OutboxEmail
from app.services import outbox
from scripts import seed as seed_script

KEY = "sd_feature4_emails_key_dddd"
ADMIN = ("admin@northwind.demo", "admin-pass-123")
MEMBER = ("liam@northwind.demo", "admin-pass-123")
HX = {"HX-Request": "true"}
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
               "MCP-Protocol-Version": "2025-06-18"}


@pytest.fixture(autouse=True)
def demo_mode(monkeypatch):
    """No real email in tests unless a test fakes SMTP itself."""
    monkeypatch.setattr(config, "SMTP_HOST", "")
    monkeypatch.setattr(config, "SMTP_FROM", "")


@pytest.fixture(scope="module")
def ws(database):
    session = db.new_session()
    try:
        result = seed_script.seed(session, api_key=KEY, admin_password=ADMIN[1], customer_password="cust-pass-123")
        session.commit()
        return result.workspace_id
    finally:
        session.close()


def browser(creds):
    c = TestClient(app, follow_redirects=False)
    assert c.post("/app/login", data={"email": creds[0], "password": creds[1]}).status_code == 303
    return c


def query(fn):
    session = db.new_session()
    try:
        return fn(session)
    finally:
        session.close()


def request_id(ws, title):
    return query(lambda s: s.scalar(select(FeatureRequest.id).where(FeatureRequest.workspace_id == ws,
                                                                    FeatureRequest.title == title)))


def emails(request):
    return query(lambda s: s.scalars(select(OutboxEmail).where(OutboxEmail.request_id == request)
                                     .order_by(OutboxEmail.id)).all())


GL = "Auto-map GL codes on card spends"


def test_preview_lists_contacts_on_linked_accounts_only(ws):
    gl = request_id(ws, GL)  # seeded as planned, evidence from Zippy Rides and Deskhive Coworking
    html = browser(ADMIN).get(f"/app/requests/{gl}").text
    assert "EMAIL CUSTOMERS · PLANNED" in html and "Nothing is sent until an admin confirms" in html
    assert "ops@zippyrides.demo" in html and "finance@deskhive.demo" in html
    for unrelated in ("kabir@tunebox.demo", "priya.nair@lumenjewels.demo", "finance@kestrelhealth.demo"):
        assert unrelated not in html
    assert "Subject: Update on your request: Auto-map GL codes on card spends" in html
    assert emails(gl) == []  # a preview queues nothing


def test_member_cannot_confirm(ws):
    gl = request_id(ws, GL)
    member = browser(MEMBER)
    assert "An admin must confirm" in member.get(f"/app/requests/{gl}").text
    assert member.post(f"/app/x/requests/{gl}/notify", headers=HX).status_code == 403
    assert emails(gl) == []


def test_admin_confirm_queues_one_email_per_contact(ws):
    gl = request_id(ws, GL)
    resp = browser(ADMIN).post(f"/app/x/requests/{gl}/notify", headers=HX)
    assert resp.status_code == 204
    rows = emails(gl)
    assert sorted(r.to_email for r in rows) == ["finance@deskhive.demo", "ops@zippyrides.demo"]
    assert {r.kind for r in rows} == {"planned"} and {r.status for r in rows} == {"logged"}  # demo mode
    zippy = next(r for r in rows if r.to_email == "ops@zippyrides.demo")
    assert zippy.subject == "Update on your request: Auto-map GL codes on card spends"
    assert zippy.body_text == ("Hi Rohan Mehta, you asked for Auto-map GL codes on card spends. It's now planned. "
                               "Planned for January. Your accountant will no longer type GL codes by hand. "
                               "— Northwind Spend\n\n" + FOOTER)


def test_saving_again_sends_no_duplicates(ws):
    gl = request_id(ws, GL)
    admin = browser(ADMIN)
    admin.post(f"/app/x/requests/{gl}/notify", headers=HX)
    admin.post(f"/app/x/requests/{gl}/field", headers=HX, data={"status": "planned"})
    assert len(emails(gl)) == 2
    assert "Everyone has been emailed about this" in admin.get(f"/app/requests/{gl}").text


def test_shipped_is_a_separate_email(ws):
    gl = request_id(ws, GL)
    admin = browser(ADMIN)
    admin.post(f"/app/x/requests/{gl}/field", headers=HX, data={"status": "shipped"})
    assert "EMAIL CUSTOMERS · SHIPPED" in admin.get(f"/app/requests/{gl}").text
    admin.post(f"/app/x/requests/{gl}/notify", headers=HX)
    shipped = [r for r in emails(gl) if r.kind == "shipped"]
    assert len(shipped) == 2 and shipped[0].subject == "It's live: Auto-map GL codes on card spends"
    assert "and it's now live." in shipped[0].body_text


def test_notify_false_contacts_get_nothing(ws):
    slack = request_id(ws, "Slack alerts for declined cards")  # Tunebox only
    session = db.new_session()
    try:
        contact = session.scalar(select(AccountContact).where(AccountContact.email == "kabir@tunebox.demo",
                                                              AccountContact.workspace_id == ws))
        contact.notify = False
        session.commit()
    finally:
        session.close()
    admin = browser(ADMIN)
    admin.post(f"/app/x/requests/{slack}/field", headers=HX, data={"status": "planned"})
    assert "No contacts on these accounts want emails" in admin.get(f"/app/requests/{slack}").text
    admin.post(f"/app/x/requests/{slack}/notify", headers=HX)
    assert emails(slack) == []


def test_no_emails_unless_planned_or_shipped(ws):
    slack = request_id(ws, "Slack alerts for declined cards")
    admin = browser(ADMIN)
    admin.post(f"/app/x/requests/{slack}/field", headers=HX, data={"status": "building"})
    assert "EMAIL CUSTOMERS" not in admin.get(f"/app/requests/{slack}").text
    assert admin.post(f"/app/x/requests/{slack}/notify", headers=HX).status_code == 400


def test_smtp_sent_and_failed(ws, monkeypatch):
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            self.host = host

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def starttls(self):
            pass

        def login(self, user, password):
            pass

        def send_message(self, msg):
            if msg["To"] == "finance@deskhive.demo":
                raise OSError("mailbox unavailable")
            sent.append((msg["To"], msg["Subject"]))

    monkeypatch.setattr(config, "SMTP_HOST", "smtp.example.test")
    monkeypatch.setattr(config, "SMTP_FROM", "updates@northwind.demo")
    monkeypatch.setattr(outbox.smtplib, "SMTP", FakeSMTP)
    assert outbox.email_mode() == "smtp"

    gl = request_id(ws, GL)
    session = db.new_session()
    try:
        # A fresh pair of rows to send: reuse the shipped kind's contacts on a new kind isn't
        # possible, so clear the shipped rows and queue them again.
        session.query(OutboxEmail).filter(OutboxEmail.request_id == gl, OutboxEmail.kind == "shipped").delete()
        ids = outbox.queue(session, ws, "1", gl)
        session.commit()
    finally:
        session.close()
    outbox.send_queued(ids)
    rows = {r.to_email: r for r in emails(gl) if r.kind == "shipped"}
    assert rows["ops@zippyrides.demo"].status == "sent" and rows["ops@zippyrides.demo"].sent_at is not None
    assert rows["finance@deskhive.demo"].status == "failed" and "mailbox unavailable" in rows["finance@deskhive.demo"].error
    assert sent == [("ops@zippyrides.demo", "It's live: Auto-map GL codes on card spends")]


def test_outbox_pages_and_settings_mode(ws):
    admin = browser(ADMIN)
    html = admin.get("/app/outbox").text
    assert "Every email sent to customers" in html and "ops@zippyrides.demo" in html and "Outbox" in html
    first = emails(request_id(ws, GL))[0]
    detail = admin.get(f"/app/outbox/{first.id}").text
    assert "Sent with SignalDesk" in detail and first.subject in detail
    assert "Demo mode (logged only)" in admin.get("/app/settings").text


def test_claude_cannot_change_status_or_send(client, ws):
    """The MCP tools take no status argument, so Claude can never trigger emails."""
    slack = request_id(ws, "Slack alerts for declined cards")
    before = query(lambda s: s.get(FeatureRequest, slack).status)
    count_before = query(lambda s: len(s.scalars(select(OutboxEmail)).all()))
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "upsert_feature_request", "arguments": {"request_id": slack, "status": "shipped"}}}
    client.post(f"/mcp/k/{KEY}", json=body, headers=MCP_HEADERS)
    assert query(lambda s: s.get(FeatureRequest, slack).status) == before
    assert query(lambda s: len(s.scalars(select(OutboxEmail)).all())) == count_before
    tools = client.post(f"/mcp/k/{KEY}", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                        headers=MCP_HEADERS).json()["result"]["tools"]
    for tool in tools:
        assert "status" not in tool["inputSchema"].get("properties", {})
        # save_email_drafts only stores drafts a person sends (tests/test_feature14_email_drafts.py).
        if tool["name"] != "save_email_drafts":
            assert not any(word in tool["name"] for word in ("email", "notify", "outbox", "send"))
