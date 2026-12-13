"""Feature 14: personal "planned" / "shipped" emails written by Claude.

Claude reads the request through get_request_contacts and stores drafts
with save_email_drafts. No AI inside the app, and no tool sends: a person
reviews, may edit, and an admin sends with the usual confirm step. Anyone
without a draft gets the plain template.
"""

import json

import pytest
from sqlalchemy import func, select
from starlette.testclient import TestClient

from app import db
from app.main import app
from app.models import Activity, EmailDraft, OutboxEmail
from app.services.outbox import FOOTER
from scripts import seed as seed_script

KEY = "sd_feature14_drafts_key_pppp"
ADMIN = ("admin@northwind.demo", "admin-pass-123")
MEMBER = ("liam@northwind.demo", "admin-pass-123")
HX = {"HX-Request": "true"}
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
               "MCP-Protocol-Version": "2025-06-18"}
ASK = "Can we get a weekly payout report by email?"
CLAUDE_BODY = ("Hi Anil, you told us \"Can we get a weekly payout report by email?\" "
               "We've planned it for next month and will tell you when it's live.")


@pytest.fixture(scope="module")
def ws(database):
    """An empty demo workspace, as after Reset demo data."""
    mp = pytest.MonkeyPatch()
    mp.setenv("DEMO_WORKSPACE_KEY", KEY)
    mp.setenv("DEMO_ADMIN_PASSWORD", ADMIN[1])
    session = db.new_session()
    try:
        result = seed_script.seed_from_env(session)
        session.commit()
        yield result.workspace_id
    finally:
        session.close()
        mp.undo()


def call(client, tool, **arguments):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
    resp = client.post("/mcp", json=body, headers={**MCP_HEADERS, "Authorization": f"Bearer {KEY}"})
    assert resp.status_code == 200, resp.text
    result = resp.json()["result"]
    text = result["content"][0]["text"] if result.get("content") else ""
    return (False, text) if result.get("isError") else (True, result.get("structuredContent") or json.loads(text))


def ok(client, tool, **arguments):
    good, data = call(client, tool, **arguments)
    assert good, data
    return data


def browser(creds):
    c = TestClient(app, follow_redirects=False)
    assert c.post("/app/login", data={"email": creds[0], "password": creds[1]}).status_code == 303
    return c


def count(model, **where):
    session = db.new_session()
    try:
        stmt = select(func.count()).select_from(model)
        for key, value in where.items():
            stmt = stmt.where(getattr(model, key) == value)
        return session.scalar(stmt)
    finally:
        session.close()


def make_request(client, title, ask, accounts):
    """One request with one quoted signal from each (account id, kind) pair."""
    sig_ids = []
    for acc in accounts:
        src = ok(client, "log_source", account_id=acc, kind="call", title=f"{title} call",
                 body=f"Notes from the call. {ask} Thanks.")
        sig_ids.append(ok(client, "log_signal", account_id=acc, source_id=src["source_id"], type="request",
                          title=title, quote=ask)["signal_id"])
    return ok(client, "upsert_feature_request", title=title, evidence_signal_ids=sig_ids,
              confirm_new=True)["request_id"]


@pytest.fixture(scope="module")
def data(ws, client):
    """Request "Weekly payout report" (Orbit Cabs + Pebble Labs), planned, with
    three linked contacts (one without an email), and an unrelated contact."""
    orbit = ok(client, "upsert_account", name="Orbit Cabs")["id"]
    pebble = ok(client, "upsert_account", name="Pebble Labs")["id"]
    other = ok(client, "upsert_account", name="Quartz Retail")["id"]
    rid = make_request(client, "Weekly payout report", ASK, [orbit, pebble])
    anil = ok(client, "add_contact", account_id=orbit, name="Anil Rao", contact_email="anil@orbitcabs.demo")
    nina = ok(client, "add_contact", account_id=pebble, name="Nina Das", contact_email="nina@pebblelabs.demo")
    no_email = ok(client, "add_contact", account_id=pebble, name="Omar")
    stranger = ok(client, "add_contact", account_id=other, name="Sam Quartz", contact_email="sam@quartz.demo")
    admin = browser(ADMIN)
    assert admin.post(f"/app/x/requests/{rid}/field", headers=HX,
                      data={"status": "planned", "portal_note": "Planned for next month."}).status_code == 204
    return {"rid": rid, "anil": anil["contact_id"], "nina": nina["contact_id"], "omar": no_email["contact_id"],
            "stranger": stranger["contact_id"]}


def draft(contact_id, subject="Your weekly payout report is planned", body=CLAUDE_BODY):
    return {"contact_id": contact_id, "subject": subject, "body": body}


# ---- get_request_contacts -------------------------------------------------------


def test_get_request_contacts_gives_quotes_per_contact(ws, client, data):
    out = ok(client, "get_request_contacts", request_id=data["rid"])
    assert (out["title"], out["status"], out["portal_note"]) == ("Weekly payout report", "planned",
                                                                 "Planned for next month.")
    people = {c["name"]: c for c in out["contacts"]}
    assert set(people) == {"Anil Rao", "Nina Das", "Omar"}  # Sam is on an unrelated account
    anil = people["Anil Rao"]
    assert (anil["contact_email"], anil["account"], anil["can_draft"]) == ("anil@orbitcabs.demo", "Orbit Cabs", True)
    assert anil["quotes"][0]["quote"] == ASK and anil["quotes"][0]["source_kind"] == "call"
    assert anil["quotes"][0]["said_on"]
    assert people["Omar"]["can_draft"] is False


# ---- save_email_drafts: validation, never sends --------------------------------


def test_drafts_only_for_linked_contacts_with_an_email(ws, client, data):
    rid = data["rid"]
    for bad, why in ((draft(data["stranger"]), "not linked"), (draft(data["omar"]), "no email"),
                     (draft(data["anil"], subject="x" * 121), "120"),
                     (draft(data["anil"], body="y" * 2001), "2000"),
                     (draft(data["anil"], body="<b>Hello</b> there"), "Plain text"),
                     (draft(data["anil"], subject=""), "subject and a body")):
        good, text = call(client, "save_email_drafts", request_id=rid, kind="planned", drafts=[bad])
        assert not good and why in text, (why, text)
    # All or nothing: one bad draft stores none of them.
    good, _ = call(client, "save_email_drafts", request_id=rid, kind="planned",
                   drafts=[draft(data["anil"]), draft(data["stranger"])])
    assert not good and count(EmailDraft, request_id=rid) == 0


def test_save_email_drafts_never_sends(ws, client, data):
    rid = data["rid"]
    before = count(OutboxEmail)
    out = ok(client, "save_email_drafts", request_id=rid, kind="planned", drafts=[draft(data["anil"])])
    assert out["sent"] is False and "Nothing was sent" in out["note"]
    assert out["app_url"].endswith(f"/app/requests/{rid}#email")
    assert [s["contact_email"] for s in out["saved"]] == ["anil@orbitcabs.demo"]
    assert count(OutboxEmail) == before  # nothing queued, nothing sent
    assert count(Activity, action="save_email_drafts", actor="claude") == 1
    # A second call replaces the unsent draft instead of adding another.
    ok(client, "save_email_drafts", request_id=rid, kind="planned", drafts=[draft(data["anil"])])
    assert count(EmailDraft, request_id=rid, contact_id=data["anil"]) == 1


def test_preview_shows_claude_draft_and_template_fallback(ws, data):
    page = browser(MEMBER).get(f"/app/requests/{data['rid']}").text
    assert "Drafted by Claude" in page and "Plain template" in page  # Anil drafted, Nina template
    assert "you told us &#34;Can we get a weekly payout report by email?&#34;" in page
    assert f"Draft the 'planned' emails for request #{data['rid']} in SignalDesk." in page
    assert "Omar (Pebble Labs): " in page  # still asked for an email


def test_a_persons_edit_overrides_claudes_text(ws, client, data):
    session = db.new_session()
    try:
        draft_id = session.scalar(select(EmailDraft.id).where(EmailDraft.contact_id == data["anil"]))
    finally:
        session.close()
    member = browser(MEMBER)
    assert member.post(f"/app/x/email-drafts/{draft_id}", headers=HX,
                       data={"subject": "Weekly payout report: planned", "body": "<i>no</i>"}).status_code == 400
    assert member.post(f"/app/x/email-drafts/{draft_id}", headers=HX,
                       data={"subject": "Weekly payout report: planned",
                             "body": "Hi Anil, the weekly payout report is planned for next month."}).status_code == 204
    page = member.get(f"/app/requests/{data['rid']}").text
    assert "Drafted by Claude · edited by Liam Patel" in page
    assert "the weekly payout report is planned for next month." in page and "you told us" not in page
    assert count(Activity, action="edit_email_draft") == 1


def test_only_an_admin_sends_and_the_edited_draft_goes_out(ws, client, data):
    rid = data["rid"]
    member = browser(MEMBER)
    assert member.post(f"/app/x/requests/{rid}/notify", headers=HX, data={"kind": ""}).status_code == 403
    admin = browser(ADMIN)
    assert "Confirm and send 2" in admin.get(f"/app/requests/{rid}").text
    assert admin.post(f"/app/x/requests/{rid}/notify", headers=HX, data={"kind": ""}).status_code == 204
    session = db.new_session()
    try:
        rows = {r.to_email: r for r in session.scalars(select(OutboxEmail).where(OutboxEmail.request_id == rid))}
        assert set(rows) == {"anil@orbitcabs.demo", "nina@pebblelabs.demo"}
        anil = rows["anil@orbitcabs.demo"]
        assert anil.subject == "Weekly payout report: planned"
        assert anil.body_text == f"Hi Anil, the weekly payout report is planned for next month.\n\n{FOOTER}"
        assert rows["nina@pebblelabs.demo"].body_text.startswith("Hi Nina Das, you asked for Weekly payout report")
        sent_by = session.scalar(select(Activity).where(Activity.action == "queue_emails",
                                                        Activity.entity_id == rid))
        assert sent_by.actor != "claude" and sent_by.detail_json["claude_drafts"] == 1
    finally:
        session.close()
    assert count(EmailDraft, request_id=rid) == 0  # used drafts are cleared
    # No duplicates: a second confirm sends nothing, and Claude cannot draft a sent email.
    assert admin.post(f"/app/x/requests/{rid}/notify", headers=HX, data={"kind": ""}).status_code == 204
    assert count(OutboxEmail, request_id=rid) == 2
    good, text = call(client, "save_email_drafts", request_id=rid, kind="planned", drafts=[draft(data["anil"])])
    assert not good and "already had the planned email" in text


def test_sending_works_with_no_drafts(ws, client, data):
    acc = ok(client, "upsert_account", name="Rivet Tools")["id"]
    rid = make_request(client, "Card spend limits per team", "We need card spend limits per team.", [acc])
    ok(client, "add_contact", account_id=acc, name="Tara Sen", contact_email="tara@rivettools.demo")
    admin = browser(ADMIN)
    assert admin.post(f"/app/x/requests/{rid}/field", headers=HX, data={"status": "shipped"}).status_code == 204
    page = admin.get(f"/app/requests/{rid}").text
    assert "Plain template" in page and "Drafted by Claude" not in page
    assert admin.post(f"/app/x/requests/{rid}/notify", headers=HX, data={"kind": ""}).status_code == 204
    session = db.new_session()
    try:
        row = session.scalar(select(OutboxEmail).where(OutboxEmail.request_id == rid))
        assert row.subject == "It's live: Card spend limits per team" and row.body_text.endswith(FOOTER)
    finally:
        session.close()


# ---- What Claude can and cannot do ----------------------------------------------


def test_no_tool_sends_changes_status_or_approves(client, ws):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    tools = client.post("/mcp", json=body, headers={**MCP_HEADERS, "Authorization": f"Bearer {KEY}"}).json()
    names = {t["name"] for t in tools["result"]["tools"]}
    assert not {n for n in names if any(w in n for w in ("send", "approve", "status"))}
    params = {p for t in tools["result"]["tools"] for p in t["inputSchema"].get("properties", {})}
    assert not params & {"status", "approved", "send", "approve"}
    init = {"jsonrpc": "2.0", "id": 2, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "test", "version": "1"}}}
    text = client.post("/mcp", json=init, headers={**MCP_HEADERS, "Authorization": f"Bearer {KEY}"}).json()
    assert "Never claim the email was sent" in text["result"]["instructions"]
