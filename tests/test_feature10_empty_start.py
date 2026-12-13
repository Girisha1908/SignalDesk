"""Feature 10: the live demo starts empty, and customer contacts come from
Claude (add_contact) or an admin (Account page).

Reset demo data / seed_from_env builds only the workspace, the team logins,
the categories, the key and the inbound token. Claude creates accounts,
signals and requests from what it is given."""

import json

import pytest
from sqlalchemy import func, select
from starlette.testclient import TestClient

from app import db
from app.main import app
from app.models import (Account, AccountContact, FeatureRequest, InboxItem, Signal, SignalCategory, User,
                        Workspace)
from app.services import outbox
from scripts import seed as seed_script

KEY = "sd_feature10_empty_key_kkkk"
ADMIN = ("admin@northwind.demo", "admin-pass-123")
MEMBER = ("liam@northwind.demo", "admin-pass-123")
HX = {"HX-Request": "true"}
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
               "MCP-Protocol-Version": "2025-06-18"}


@pytest.fixture(scope="module")
def ws(database, monkeypatch_module):
    """The live demo's empty start, built exactly as Reset demo data does."""
    monkeypatch_module.setenv("DEMO_WORKSPACE_KEY", KEY)
    monkeypatch_module.setenv("DEMO_ADMIN_PASSWORD", ADMIN[1])
    session = db.new_session()
    try:
        result = seed_script.seed_from_env(session)
        session.commit()
        return result.workspace_id
    finally:
        session.close()


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


def count(ws_id, model):
    session = db.new_session()
    try:
        return session.scalar(select(func.count()).select_from(model).where(model.workspace_id == ws_id))
    finally:
        session.close()


def browser(creds):
    c = TestClient(app, follow_redirects=False)
    assert c.post("/app/login", data={"email": creds[0], "password": creds[1]}).status_code == 303
    return c


def call(client, tool, **arguments):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
    resp = client.post("/mcp", json=body, headers={**MCP_HEADERS, "Authorization": f"Bearer {KEY}"})
    assert resp.status_code == 200, resp.text
    result = resp.json()["result"]
    text = result["content"][0]["text"] if result.get("content") else ""
    if result.get("isError"):
        return False, text
    return True, result.get("structuredContent") or json.loads(text)


def ok(client, tool, **arguments):
    good, data = call(client, tool, **arguments)
    assert good, data
    return data


# ---- Empty start ------------------------------------------------------------


def test_reset_builds_an_empty_workspace(ws):
    for model in (Account, Signal, FeatureRequest, AccountContact):
        assert count(ws, model) == 0, model.__name__
    assert count(ws, InboxItem) == 2  # the Tunebox call note and the Deskhive email
    assert count(ws, SignalCategory) == 6
    session = db.new_session()
    try:
        roles = sorted(session.scalars(select(User.role).where(User.workspace_id == ws)))
        assert roles == ["admin", "member"]  # no customer login until the account exists
        assert session.get(Workspace, ws).api_key_last4 == KEY[-4:]
    finally:
        session.close()


@pytest.mark.parametrize("path", ["/app", "/app/requests", "/app/signals", "/app/accounts", "/app/tasks",
                                  "/app/inbox", "/app/outbox", "/app/activity", "/app/settings", "/app/digest"])
def test_every_team_page_works_when_empty(ws, path):
    assert browser(ADMIN).get(path).status_code == 200


def test_claude_creates_the_account_from_a_call(ws, client):
    assert ok(client, "list_accounts")["accounts"] == []
    acc = ok(client, "upsert_account", name="Zippy Rides", domain="zippyrides.demo", segment="Enterprise")
    # A demo customer: its ARR and tier come from scripts/demo_accounts.py, not Claude's guess.
    assert acc["created"] and (acc["segment"], acc["arr"]) == ("mid_market", 18_00_000)
    src = ok(client, "log_source", account_id=acc["id"], kind="call", title="Zippy call",
             body="Rohan said: Can it just land in our inbox?")["source_id"]
    ok(client, "log_signal", account_id=acc["id"], source_id=src, type="request", title="Report by email",
       quote="Can it just land in our inbox?")
    assert count(ws, Signal) == 1 and count(ws, Account) == 1
    # Any other company Claude creates gets no ARR and keeps Claude's segment.
    other = ok(client, "upsert_account", name="Brightpath Logistics", domain="brightpath.demo", segment="smb")
    assert (other["segment"], other["arr"]) == ("smb", None)


# ---- Contacts ---------------------------------------------------------------


def test_claude_adds_a_contact_once(ws, client):
    acc = ok(client, "list_accounts", query="Zippy")["accounts"][0]["id"]
    first = ok(client, "add_contact", account_id=acc, name="Rohan Mehta", contact_email="Ops@ZippyRides.demo")
    assert first["created"] and first["contact_email"] == "ops@zippyrides.demo" and first["notify"]
    again = ok(client, "add_contact", account_id=acc, name="Rohan M", contact_email="ops@zippyrides.demo")
    assert not again["created"] and again["contact_id"] == first["contact_id"]
    good, text = call(client, "add_contact", account_id=acc, name="Rohan", contact_email="not-an-email")
    assert not good and "valid email" in text


def test_admin_adds_and_switches_off_a_contact_member_cannot(ws, client):
    acc = ok(client, "list_accounts", query="Zippy")["accounts"][0]["id"]
    admin, member = browser(ADMIN), browser(MEMBER)
    assert member.post(f"/app/x/accounts/{acc}/contacts", data={"name": "Asha", "email": "asha@zippyrides.demo"},
                       headers=HX).status_code == 403
    assert admin.post(f"/app/x/accounts/{acc}/contacts", data={"name": "Asha", "email": "asha@zippyrides.demo"},
                      headers=HX).status_code == 204
    dup = admin.post(f"/app/x/accounts/{acc}/contacts", data={"name": "Asha", "email": "asha@zippyrides.demo"},
                     headers=HX)
    assert dup.status_code == 400 and "already a contact" in dup.text
    page = admin.get(f"/app/accounts/{acc}").text
    assert "asha@zippyrides.demo" in page and "ops@zippyrides.demo" in page and "Add contact" in page

    session = db.new_session()
    try:
        asha = session.scalar(select(AccountContact).where(AccountContact.email == "asha@zippyrides.demo",
                                                           AccountContact.workspace_id == ws))
    finally:
        session.close()
    assert member.post(f"/app/x/contacts/{asha.id}/notify", data={"notify": "false"},
                       headers=HX).status_code == 403
    assert admin.post(f"/app/x/contacts/{asha.id}/notify", data={"notify": "false"},
                      headers=HX).status_code == 204


def test_only_notify_contacts_on_the_requests_accounts_are_emailed(ws, client):
    acc = ok(client, "list_accounts", query="Zippy")["accounts"][0]["id"]
    sig = ok(client, "search_signals", terms=["inbox"])["signals"][0]["id"]
    req = ok(client, "upsert_feature_request", title="Email the expense report", evidence_signal_ids=[sig],
             description="Send the report by email", confirm_new=True)
    session = db.new_session()
    try:
        emails = sorted(c.email for c, _ in outbox.recipients(session, ws, req["request_id"]))
    finally:
        session.close()
    assert emails == ["ops@zippyrides.demo"]  # Asha was switched off
    assert acc


def test_contacts_never_cross_workspaces(ws, client):
    session = db.new_session()
    try:
        other = Workspace(name="Other", slug="contacts-other", api_key_hash="x" * 64, api_key_last4="zzzz")
        session.add(other)
        session.flush()
        other_acc = Account(workspace_id=other.id, name="Other Account")
        session.add(other_acc)
        session.commit()
        other_acc_id = other_acc.id
    finally:
        session.close()
    good, text = call(client, "add_contact", account_id=other_acc_id, name="X", contact_email="x@other.demo")
    assert not good and "No account" in text
