"""Feature 13: evaluators' own companies, with unknown revenue and missing
contact emails. Plain code only.

- Unknown ARR is NULL and shows "Not set" with "Add ARR", never ₹0.
- A request's ARR sums KNOWN ARR only: "₹18L + 2 accounts not set".
- Requests rank by known ARR, then by number of accounts; a banner asks for
  the missing revenue and links to Accounts filtered to "ARR not set".
- A contact named without an email is saved with none and shown as
  "Name (Account): no email, add one"; it is never emailed until added.
- Only the five demo company names auto-fill ARR and tier.
"""

import json

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app import db
from app.main import app
from app.models import Account
from app.services import outbox
from scripts import seed as seed_script

KEY = "sd_feature13_unknown_key_nnnn"
ADMIN = ("admin@northwind.demo", "admin-pass-123")
MEMBER = ("liam@northwind.demo", "admin-pass-123")
HX = {"HX-Request": "true"}
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
               "MCP-Protocol-Version": "2025-06-18"}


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


def account(client, name):
    return ok(client, "upsert_account", name=name)["id"]


def request_with(client, title, *account_ids):
    """One request backed by one quoted signal from each account."""
    sig_ids = []
    for acc in account_ids:
        quote = f"We need {title.lower()} for our team."
        src = ok(client, "log_source", account_id=acc, kind="call", title=f"{title} call", body=f"Notes. {quote}")
        sig_ids.append(ok(client, "log_signal", account_id=acc, source_id=src["source_id"], type="request",
                          title=title, quote=quote)["signal_id"])
    return ok(client, "upsert_feature_request", title=title, evidence_signal_ids=sig_ids, confirm_new=True)


@pytest.fixture(scope="module")
def data(ws, client):
    """Zippy Rides (a demo name: 18L) and three companies the demo map does not know."""
    ids = {name: account(client, name) for name in
           ("Zippy Rides", "Acme Corp", "Brightpath Logistics", "Coral Foods", "Delta Freight")}
    mixed = request_with(client, "Bulk card issuing", ids["Zippy Rides"], ids["Acme Corp"], ids["Brightpath Logistics"])
    unknown_many = request_with(client, "Hindi language support", ids["Acme Corp"], ids["Brightpath Logistics"],
                                ids["Coral Foods"])
    unknown_one = request_with(client, "Dark mode for receipts", ids["Delta Freight"])
    return {"ids": ids, "mixed": mixed, "unknown_many": unknown_many, "unknown_one": unknown_one}


# ---- Unknown ARR -------------------------------------------------------------


def test_new_account_shows_not_set_not_zero(ws, data):
    acme = data["ids"]["Acme Corp"]
    session = db.new_session()
    try:
        assert session.get(Account, acme).arr is None  # stored NULL, not 0
    finally:
        session.close()
    member = browser(MEMBER)
    page = member.get(f"/app/accounts/{acme}").text
    assert "Not set" in page and "Add ARR" in page and "₹0" not in page
    accounts = member.get("/app/accounts").text
    assert "Not set" in accounts and f'href="/app/accounts/{acme}#arr"' in accounts and "₹0" not in accounts


def test_request_arr_is_the_partial_sum_of_known_revenue(ws, client, data):
    assert (data["mixed"]["arr"], data["mixed"]["arr_not_set"]) == (18_00_000, 2)
    member = browser(MEMBER)
    assert "₹18L + 2 accounts not set" in member.get("/app/requests").text
    detail = member.get(f"/app/requests/{data['mixed']['request_id']}").text
    assert "₹18L + 2 accounts not set" in detail and 'href="/app/accounts?arr=missing"' in detail
    all_unknown = member.get(f"/app/requests/{data['unknown_one']['request_id']}").text
    assert "Not set</b> ARR asking" in all_unknown and "₹0" not in all_unknown


def test_sorting_ranks_known_arr_then_accounts(ws, data):
    html = browser(MEMBER).get("/app/requests").text
    order = [html.index(t) for t in ("Bulk card issuing", "Hindi language support", "Dark mode for receipts")]
    assert order == sorted(order)  # 18L known; then 3 accounts unknown; then 1 account unknown


def test_banner_links_to_accounts_with_arr_not_set(ws, data):
    member = browser(MEMBER)
    html = member.get("/app/requests").text
    assert "4 accounts have no revenue yet. Add it to rank requests by money." in html
    missing = member.get("/app/accounts?arr=missing").text
    assert "Acme Corp" in missing and "Delta Freight" in missing and "Zippy Rides" not in missing


def test_member_adds_arr_and_the_request_updates(ws, client, data):
    member = browser(MEMBER)
    delta = data["ids"]["Delta Freight"]
    assert member.post(f"/app/x/accounts/{delta}/arr", headers=HX, data={"arr": "500000"}).status_code == 204
    assert "₹5L" in member.get(f"/app/requests/{data['unknown_one']['request_id']}").text
    assert member.post(f"/app/x/accounts/{delta}/arr", headers=HX, data={"arr": ""}).status_code == 204
    session = db.new_session()
    try:
        assert session.get(Account, delta).arr is None  # cleared back to "not set"
    finally:
        session.close()


def test_only_the_five_demo_names_auto_fill(ws, client):
    near = ok(client, "upsert_account", name="Zippy Rides Logistics", domain="zippyrides-logistics.demo")
    assert (near["arr"], near["segment"]) == (None, None)
    by_domain_only = ok(client, "upsert_account", name="Kestrel Clinics", domain="kestrelhealth.demo")
    assert by_domain_only["name"] == "Kestrel Clinics" and by_domain_only["arr"] is None
    demo = ok(client, "upsert_account", name="  lumen   jewels ")
    assert (demo["arr"], demo["segment"]) == (9_00_000, "smb")


# ---- Contacts without email ----------------------------------------------------


def test_contact_without_email_shows_the_add_email_prompt(ws, client, data):
    acme = data["ids"]["Acme Corp"]
    ravi = ok(client, "add_contact", account_id=acme, name="Ravi")
    assert ravi["created"] and ravi["contact_email"] is None
    assert not ok(client, "add_contact", account_id=acme, name="ravi")["created"]  # same person, once

    rid = data["mixed"]["request_id"]
    admin = browser(ADMIN)
    assert admin.post(f"/app/x/requests/{rid}/field", headers=HX, data={"status": "shipped"}).status_code == 204
    page = admin.get(f"/app/requests/{rid}").text
    assert "Ravi (Acme Corp): " in page and "no email, add one" in page
    assert f'hx-post="/app/x/contacts/{ravi["contact_id"]}/email"' in page
    session = db.new_session()
    try:
        assert outbox.recipients(session, ws, rid) == []  # never emailed without an address
    finally:
        session.close()

    # Members see the prompt but cannot add the address; an admin can.
    member = browser(MEMBER)
    assert member.post(f"/app/x/contacts/{ravi['contact_id']}/email", headers=HX,
                       data={"email": "ravi@acme.demo"}).status_code == 403
    assert admin.post(f"/app/x/contacts/{ravi['contact_id']}/email", headers=HX,
                      data={"email": "not an email"}).status_code == 400
    assert admin.post(f"/app/x/contacts/{ravi['contact_id']}/email", headers=HX,
                      data={"email": "Ravi@Acme.demo"}).status_code == 204
    page = admin.get(f"/app/requests/{rid}").text
    assert "no email, add one" not in page and "ravi@acme.demo" in page and "Confirm and send 1" in page


def test_claude_fills_the_email_when_a_later_source_gives_it(ws, client, data):
    coral = data["ids"]["Coral Foods"]
    first = ok(client, "add_contact", account_id=coral, name="Sana Kapoor")
    later = ok(client, "add_contact", account_id=coral, name="Sana Kapoor", contact_email="sana@coralfoods.demo")
    assert later["contact_id"] == first["contact_id"] and later["contact_email"] == "sana@coralfoods.demo"


def test_instructions_forbid_estimated_revenue_and_guessed_emails(client):
    body = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "test", "version": "1"}}}
    resp = client.post("/mcp", json=body, headers={**MCP_HEADERS, "Authorization": f"Bearer {KEY}"})
    text = resp.json()["result"]["instructions"]
    assert "Never estimate revenue." in text and "Never guess or invent an address" in text
